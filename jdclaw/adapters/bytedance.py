import os
import time
from typing import Any, Dict, List

from ..browser import extract_body_with_playwright, extract_links_with_playwright
from ..http import HttpError
from ..models import Job
from ..utils import first_present, html_document, timestamp_to_iso
from .base import Adapter


class BytedanceAdapter(Adapter):
    company = "bytedance"
    list_url = "https://jobs.bytedance.com/campus/position"
    api_url = "https://jobs.bytedance.com/api/v1/search/job/posts"
    default_project_ids = ["7649336829398468869"]
    request_headers = {
        "Referer": list_url,
        "Portal-Channel": "campus",
        "Portal-Platform": "pc",
        "website-path": "campus",
    }

    def list_jobs(self, limit: int) -> List[Job]:
        try:
            jobs = self.list_jobs_page(1, limit)
            if jobs:
                return jobs[:limit]
        except HttpError:
            pass
        links = extract_links_with_playwright(self.list_url, ["/campus/position/", "/detail"], limit)
        return [self._job_from_url(link) for link in links]

    def fetch_job_html(self, job: Job) -> str:
        raw = job.raw
        if raw.get("description") or raw.get("requirement"):
            return html_document(
                job.title,
                {
                    "职位信息": self._job_info(raw),
                    "职位描述": raw.get("description"),
                    "职位要求": raw.get("requirement"),
                },
            )
        rendered = extract_body_with_playwright(
            job.url,
            [".jobDetail__RDD3c", ".job-detail", "[class*=jobDetail]", "main"],
        )
        if not rendered:
            raise RuntimeError(f"Unable to render job detail: {job.url}")
        return rendered

    def _list_jobs_from_api(self, limit: int, offset: int) -> List[Job]:
        subject_ids = _campus_project_ids()
        category_ids = _campus_category_ids()
        request_payload = {
            "keyword": "",
            "limit": limit,
            "offset": offset,
            "job_category_id_list": category_ids,
            "tag_id_list": [],
            "location_code_list": [],
            "subject_id_list": subject_ids,
            "recruitment_id_list": [],
            "portal_type": 3,
            "job_function_id_list": [],
            "storefront_id_list": [],
            "portal_entrance": 1,
        }
        params = {
            "keyword": "",
            "limit": limit,
            "offset": offset,
            "job_category_id_list": ",".join(category_ids),
            "tag_id_list": "",
            "location_code_list": "",
            "subject_id_list": ",".join(subject_ids),
            "recruitment_id_list": "",
            "portal_type": 3,
            "job_function_id_list": "",
            "storefront_id_list": "",
            "portal_entrance": 1,
        }
        payload = None
        last_exc = None
        for attempt in range(3):
            try:
                payload = self.http.post_json(
                    self.api_url,
                    request_payload,
                    headers=self.request_headers,
                    params=params,
                )
                break
            except (HttpError, OSError) as exc:
                last_exc = exc
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))
        if payload is None:
            raise RuntimeError(f"Unable to fetch Bytedance jobs: {last_exc}")
        rows = payload.get("data", {}).get("job_post_list", [])
        jobs = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            job_id = first_present(item, ["id", "job_id", "job_post_id", "position_id"])
            title = first_present(item, ["title", "name", "position_name", "job_name"])
            if not job_id or not title:
                continue
            url = f"https://jobs.bytedance.com/campus/position/{job_id}/detail"
            jobs.append(
                Job(
                    self.company,
                    job_id,
                    title,
                    url,
                    item,
                    posted_at=timestamp_to_iso(item.get("publish_time")),
                )
            )
        return jobs

    def _job_from_url(self, url: str) -> Job:
        job_id = url.rstrip("/").split("/")[-2 if url.rstrip("/").endswith("/detail") else -1]
        return Job(self.company, job_id, job_id, url, {})

    def _job_info(self, raw: Dict[str, Any]) -> str:
        fields = [
            first_present(raw, ["city_info", "city", "location", "locations"]),
            first_present(raw, ["job_category", "category", "function_category"]),
            first_present(raw, ["recruit_type", "type"]),
        ]
        return "\n".join(field for field in fields if field)

    def list_jobs_page(self, page: int, page_size: int) -> List[Job]:
        return self._list_jobs_from_api(page_size, (page - 1) * page_size)


def _campus_project_ids() -> List[str]:
    raw = os.environ.get("BYTEDANCE_CAMPUS_PROJECT_IDS", "")
    if not raw.strip():
        return BytedanceAdapter.default_project_ids.copy()
    return [value.strip() for value in raw.split(",") if value.strip()]


def _campus_category_ids() -> List[str]:
    raw = os.environ.get("BYTEDANCE_CAMPUS_CATEGORY_IDS", "")
    return [value.strip() for value in raw.split(",") if value.strip()]
