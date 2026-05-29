import json
import re
from typing import Any, Iterable, List

from ..browser import extract_body_with_playwright, extract_links_with_playwright
from ..http import HttpError
from ..models import Job
from ..utils import first_present, html_document
from .base import Adapter


class TencentAdapter(Adapter):
    company = "tencent"
    list_url = "https://join.qq.com/post.html?pid=1"
    api_candidates = (
        "https://join.qq.com/api/post/Query",
        "https://join.qq.com/api/v1/position/search",
    )

    def list_jobs(self, limit: int) -> List[Job]:
        for url in self.api_candidates:
            try:
                payload = self.http.post_json(
                    url,
                    {"pageIndex": 1, "pageSize": limit, "pid": 1},
                    headers={"Referer": self.list_url},
                )
                jobs = self._jobs_from_payload(payload)
                if jobs:
                    return jobs[:limit]
            except HttpError:
                continue
        links = extract_links_with_playwright(self.list_url, ["join.qq.com", "post"], limit)
        return [self._job_from_url(link) for link in links]

    def fetch_job_html(self, job: Job) -> str:
        raw = job.raw
        if raw.get("Responsibility") or raw.get("Requirement") or raw.get("content"):
            return html_document(
                job.title,
                {
                    "职位信息": first_present(raw, ["LocationName", "Location", "BGName"]),
                    "职位描述": first_present(raw, ["Responsibility", "responsibility", "content"]),
                    "职位要求": first_present(raw, ["Requirement", "requirement"]),
                },
            )
        rendered = extract_body_with_playwright(
            job.url,
            [".post-detail", "[class*=post-detail]", "[class*=detail]", "main", "#app"],
        )
        if not rendered:
            raise RuntimeError(f"Unable to render job detail: {job.url}")
        return rendered

    def _jobs_from_payload(self, payload: Any) -> List[Job]:
        jobs = []
        for item in _walk_dicts(payload):
            job_id = first_present(item, ["PostId", "postId", "id", "ID"])
            title = first_present(item, ["RecruitPostName", "PostName", "title", "name"])
            if not job_id or not title:
                continue
            url = f"https://join.qq.com/post_detail.html?pid=1&id={job_id}"
            jobs.append(Job(self.company, job_id, title, url, item))
        return jobs

    def _job_from_url(self, url: str) -> Job:
        match = re.search(r"(?:id|postId|post_id)=([^&#]+)", url)
        job_id = match.group(1) if match else url.rstrip("/").split("/")[-1]
        return Job(self.company, job_id, job_id, url, {})


def _walk_dicts(value: Any) -> Iterable[dict]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)
