import re
import time
from dataclasses import replace
from html import unescape
from typing import Any, Iterable, List

from ..browser import extract_body_with_playwright, extract_links_with_playwright
from ..http import HttpError
from ..models import Job
from ..utils import date_text_to_iso, first_present, html_document
from .base import Adapter


class TencentAdapter(Adapter):
    company = "tencent"
    reliable_posted_at = False
    list_url = "https://join.qq.com/post.html?pid=1"
    search_url = "https://join.qq.com/api/v1/position/searchPosition"
    detail_url = "https://join.qq.com/api/v1/jobDetails/getJobDetailsByPostId"

    def list_jobs(self, limit: int) -> List[Job]:
        try:
            jobs = self.list_jobs_page(1, limit)
            if jobs:
                return jobs[:limit]
        except HttpError:
            pass
        links = extract_links_with_playwright(self.list_url, ["join.qq.com", "post"], limit)
        return [self._job_from_url(link) for link in links]

    def fetch_job_html(self, job: Job) -> str:
        rendered = job.raw.get("_detail_html")
        if rendered:
            return rendered
        raw = job.raw
        if raw:
            html = self._html_from_raw(job)
            if html:
                return html
        detail = self._fetch_job_detail(job)
        if detail:
            html = self._html_from_raw(replace(job, raw={**raw, **detail}))
            if html:
                return html
        if raw:
            html = self._html_from_raw(job, require_description=False)
            if html:
                return html
        rendered = extract_body_with_playwright(
            job.url,
            [".detail", ".post_detail", "[class*=detail]", "main", "#app"],
            wait_ms=6000,
        )
        if rendered:
            return rendered
        if raw:
            html = self._html_from_raw(job, require_description=False)
            if html:
                return html
        raise RuntimeError(f"Unable to render job detail: {job.url}")

    def hydrate_job(self, job: Job) -> Job:
        if job.posted_at:
            return job
        try:
            rendered = extract_body_with_playwright(
                job.url,
                [".detail", ".post_detail", "[class*=detail]", "main", "#app"],
                wait_ms=6000,
            )
        except Exception:
            return job
        if not rendered:
            return job
        posted_at = _extract_posted_at(rendered)
        raw = dict(job.raw)
        raw["_detail_html"] = rendered
        if posted_at:
            raw["_posted_at"] = posted_at
        return replace(job, raw=raw, posted_at=posted_at)

    def list_jobs_page(self, page: int, page_size: int) -> List[Job]:
        payload = self.http.post_json(
            self.search_url,
            {
                "projectIdList": [],
                "projectMappingIdList": [2, 104, 1, 14, 20, 5],
                "keyword": "",
                "bgList": [],
                "workCountryType": 0,
                "workCityList": [],
                "recruitCityList": [],
                "positionFidList": [],
                "pageIndex": page,
                "pageSize": page_size,
            },
            params={"timestamp": int(time.time() * 1000)},
            headers={"Referer": self.list_url},
        )
        return self._jobs_from_payload(payload)

    def _jobs_from_payload(self, payload: Any) -> List[Job]:
        jobs = []
        for item in _walk_dicts(payload):
            job_id = first_present(item, ["postId", "PostId", "id", "ID"])
            title = first_present(
                item,
                ["positionTitle", "RecruitPostName", "PostName", "title", "name"],
            )
            if not job_id or not title:
                continue
            url = f"https://join.qq.com/post_detail.html?postid={job_id}"
            jobs.append(Job(self.company, job_id, title, url, item))
        return jobs

    def _job_from_url(self, url: str) -> Job:
        match = re.search(r"(?:postid|id|postId|post_id)=([^&#]+)", url, re.I)
        job_id = match.group(1) if match else url.rstrip("/").split("/")[-1]
        return Job(self.company, job_id, job_id, url, {})

    def _fetch_job_detail(self, job: Job) -> dict:
        try:
            payload = self.http.get_json(
                self.detail_url,
                params={"postId": job.job_id, "timestamp": int(time.time() * 1000)},
                headers={"Referer": job.url},
            )
        except HttpError:
            return {}
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def _html_from_raw(self, job: Job, require_description: bool = True) -> str:
        raw = job.raw
        description = first_present(raw, ["Responsibility", "responsibility", "content", "desc"])
        requirement = first_present(raw, ["Requirement", "requirement", "request"])
        if require_description and not (description or requirement):
            return ""
        return html_document(
            job.title,
            {
                "职位信息": "\n".join(
                    filter(
                        None,
                        [
                            first_present(raw, ["workCities", "LocationName", "Location", "workCityList"]),
                            first_present(raw, ["bgs", "BGName", "tidName"]),
                            first_present(raw, ["projectName", "recruitLabelName"]),
                        ],
                    )
                ),
                "职位描述": description,
                "职位要求": requirement,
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


def _extract_posted_at(html: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    for pattern in [
        r"(?:发布时间|发布日期|更新日期|更新于|发布于)\s*[:：]?\s*(20\d{2}\s*(?:-|/|年)\s*\d{1,2}\s*(?:-|/|月)\s*\d{1,2})",
        r"(20\d{2}\s*(?:-|/|年)\s*\d{1,2}\s*(?:-|/|月)\s*\d{1,2})",
    ]:
        match = re.search(pattern, text)
        if match:
            return date_text_to_iso(match.group(1) if match.lastindex else match.group(0)) or ""
    return ""
