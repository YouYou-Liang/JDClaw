from typing import Any, Iterable, List

from ..browser import extract_body_with_playwright, extract_links_with_playwright
from ..http import HttpError
from ..models import Job
from ..utils import first_present, html_document, timestamp_to_iso
from .base import Adapter


class AlibabaAdapter(Adapter):
    company = "alibaba"
    list_url = "https://campus-talent.alibaba.com/campus/position"
    search_url = "https://campus-talent.alibaba.com/position/search"
    detail_url = "https://campus-talent.alibaba.com/position/detail"
    batch_id = 100000540002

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
        payload = self.http.post_json(
            self.search_url,
            {
                "batchId": self.batch_id,
                "pageSize": page_size,
                "pageIndex": page,
                "channel": "campus_group_official_site",
                "language": "zh",
            },
            params={"_csrf": csrf},
            headers={"Referer": self.list_url, "X-Requested-With": "XMLHttpRequest"},
        )
        return self._jobs_from_payload(payload)

    def _jobs_from_payload(self, payload: Any) -> List[Job]:
        jobs = []
        for item in _walk_dicts(payload):
            job_id = first_present(item, ["id", "positionId", "code"])
            title = first_present(item, ["name", "title", "positionName"])
            if not job_id or not title:
                continue
            url = f"https://campus-talent.alibaba.com/campus/position/{job_id}?batchId={self.batch_id}"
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
