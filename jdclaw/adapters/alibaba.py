import os
import time
from typing import Any, Iterable, List, Optional

from ..browser import extract_body_with_playwright, extract_links_with_playwright
from ..http import HttpError
from ..models import Job
from ..utils import first_present, html_document, timestamp_to_iso, unique_jobs
from .base import Adapter


class AlibabaAdapter(Adapter):
    company = "alibaba"
    list_url = "https://campus-talent.alibaba.com/campus/position"
    batch_url = "https://campus-talent.alibaba.com/searchCondition/listBatch"
    search_url = "https://campus-talent.alibaba.com/position/search"
    detail_url = "https://campus-talent.alibaba.com/position/detail"
    fallback_batch_id = 100000760001
    batch_id = None
    category_values = None

    def list_jobs(self, limit: int) -> List[Job]:
        try:
            jobs = self.list_jobs_page(1, limit)
            if jobs:
                return jobs[:limit]
        except HttpError:
            pass
        links = extract_links_with_playwright(self.list_url, ["/campus/position/"], limit)
        return [self._job_from_url(link) for link in links]

    def fetch_job_html(self, job: Job) -> str:
        raw = dict(job.raw)
        if raw.get("description") or raw.get("requirement") or raw.get("jobDescription"):
            return self._html_from_raw(job, raw)
        try:
            payload = self.http.post_json(
                self.detail_url,
                {
                    "id": job.job_id.split("?")[0],
                    "channel": "campus_group_official_site",
                    "language": "zh",
                },
                params={"_csrf": self.http.cookie_value("XSRF-TOKEN")},
                headers={"Referer": job.url, "X-Requested-With": "XMLHttpRequest"},
            )
            detail = _first_dict_with_title(payload) or payload
            return self._html_from_raw(job, detail)
        except HttpError:
            rendered = extract_body_with_playwright(
                job.url,
                [".position-detail", "[class*=positionDetail]", "[class*=jobDetail]", "main"],
            )
            if not rendered:
                raise RuntimeError(f"Unable to render job detail: {job.url}")
            return rendered

    def list_jobs_page(self, page: int, page_size: int) -> List[Job]:
        self.http.get_text(self.list_url)
        csrf = self.http.cookie_value("XSRF-TOKEN")
        batch_id = self._current_batch_id(csrf)
        jobs: List[Job] = []
        for category in self._current_category_values(batch_id, csrf):
            payload = self._search_positions(batch_id, page, page_size, csrf, category)
            jobs.extend(self._jobs_from_payload(payload))
        return list(unique_jobs(jobs))

    def _search_positions(
        self,
        batch_id: int,
        page: int,
        page_size: int,
        csrf: Optional[str],
        category: Optional[str] = None,
    ) -> Any:
        request_payload = {
            "batchId": batch_id,
            "pageSize": page_size,
            "pageIndex": page,
            "channel": "campus_group_official_site",
            "language": "zh",
        }
        if category:
            request_payload["subCategories"] = category
        for attempt in range(3):
            try:
                return self.http.post_json(
                    self.search_url,
                    request_payload,
                    params={"_csrf": csrf},
                    headers={"Referer": self.list_url, "X-Requested-With": "XMLHttpRequest"},
                )
            except (HttpError, OSError):
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError("Unable to fetch Alibaba jobs")

    def _current_batch_id(self, csrf: Optional[str]) -> int:
        if self.batch_id:
            return int(self.batch_id)
        try:
            payload = self.http.post_json(
                self.batch_url,
                {"channel": "campus_group_official_site", "language": "zh"},
                params={"_csrf": csrf},
                headers={"Referer": self.list_url, "X-Requested-With": "XMLHttpRequest"},
            )
        except HttpError:
            return self.fallback_batch_id

        batch_id = _select_current_batch_id(payload)
        if not batch_id:
            return self.fallback_batch_id
        self.batch_id = batch_id
        return batch_id

    def _current_category_values(self, batch_id: int, csrf: Optional[str]) -> List[Optional[str]]:
        if self.category_values:
            return list(self.category_values)

        env_values = _env_values("ALIBABA_CAMPUS_CATEGORIES")
        if env_values:
            self.category_values = env_values
            return list(self.category_values)

        try:
            payload = self.http.post_json(
                "https://campus-talent.alibaba.com/searchCondition/list",
                {"batchId": batch_id, "channel": "campus_group_official_site", "language": "zh"},
                params={"_csrf": csrf},
                headers={"Referer": self.list_url, "X-Requested-With": "XMLHttpRequest"},
            )
        except HttpError:
            self.category_values = [None]
            return list(self.category_values)

        values = _category_values(payload)
        self.category_values = values or [None]
        return list(self.category_values)

    def _jobs_from_payload(self, payload: Any) -> List[Job]:
        jobs = []
        for item in _walk_dicts(payload):
            job_id = first_present(item, ["id", "positionId", "code"])
            title = first_present(item, ["name", "title", "positionName"])
            if not job_id or not title:
                continue
            batch_id = first_present(item, ["batchId"], str(self.batch_id or self.fallback_batch_id))
            url = f"https://campus-talent.alibaba.com/campus/position/{job_id}?batchId={batch_id}"
            jobs.append(
                Job(
                    self.company,
                    job_id,
                    title,
                    url,
                    item,
                    posted_at=timestamp_to_iso(item.get("publishTime") or item.get("modifyTime")),
                )
            )
        return jobs

    def _job_from_url(self, url: str) -> Job:
        job_id = url.rstrip("/").split("/")[-1]
        return Job(self.company, job_id, job_id, url, {})

    def _html_from_raw(self, job: Job, raw: Any) -> str:
        if not isinstance(raw, dict):
            raw = {}
        return html_document(
            first_present(raw, ["name", "title", "positionName"], job.title),
            {
                "职位信息": "\n".join(
                    filter(
                        None,
                        [
                            first_present(raw, ["workLocation", "workPlace", "location"]),
                            first_present(raw, ["departmentName", "department"]),
                        ],
                    )
                ),
                "职位描述": first_present(raw, ["description", "jobDescription", "content"]),
                "职位要求": first_present(raw, ["requirement", "jobRequirement", "qualification"]),
            },
        )


def _walk_dicts(value: Any) -> Iterable[dict]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)


def _first_dict_with_title(value: Any) -> Any:
    for item in _walk_dicts(value):
        if any(key in item for key in ("name", "title", "positionName")):
            return item
    return None


def _select_current_batch_id(payload: Any) -> Optional[int]:
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, dict):
        return None

    for group_name in content.get("sequence") or ["graduate", "topTalentPlan", "internship"]:
        batches = content.get(group_name)
        if not isinstance(batches, list):
            continue
        for batch in batches:
            if not isinstance(batch, dict):
                continue
            batch_id = batch.get("id")
            if batch_id:
                try:
                    return int(batch_id)
                except (TypeError, ValueError):
                    continue
    return None


def _category_values(payload: Any) -> List[str]:
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, dict):
        return []

    for search_item in content.get("searchItems") or []:
        if not isinstance(search_item, dict) or search_item.get("type") != "category":
            continue
        values = []
        for item in search_item.get("items") or []:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if value is not None and value != "":
                values.append(str(value))
        return values
    return []


def _env_values(name: str) -> List[str]:
    raw = os.environ.get(name, "")
    return [value.strip() for value in raw.split(",") if value.strip()]
