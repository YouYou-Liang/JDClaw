from pathlib import Path
from typing import Iterable, List, Optional

from .adapters import ADAPTERS, company_names
from .http import HttpClient
from .models import CrawlResult, Job
from .state import CrawlState
from .storage import HtmlStore
from .utils import iso_to_datetime, parse_since_date, unique_jobs


def crawl_company(company: str, limit: int, output_dir: str = "output") -> List[CrawlResult]:
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if company == "all":
        return crawl_companies(company_names(), limit, output_dir)
    adapter_cls = ADAPTERS.get(company)
    if not adapter_cls:
        raise ValueError(f"Unknown company: {company}. Available: {', '.join(company_names())}")

    adapter = adapter_cls(HttpClient())
    store = HtmlStore(output_dir)
    results = []
    try:
        jobs = list(unique_jobs(adapter.list_jobs(limit)))[:limit]
    except Exception as exc:
        return [
            CrawlResult(
                company=company,
                job_id="LIST",
                title="job list",
                url="",
                output_path=None,
                ok=False,
                error=str(exc),
            )
        ]
    for job in jobs:
        try:
            html = adapter.fetch_job_html(job)
            output_path = store.save(job, html)
            results.append(
                CrawlResult(job.company, job.job_id, job.title, job.url, output_path, True)
            )
        except Exception as exc:
            results.append(
                CrawlResult(job.company, job.job_id, job.title, job.url, None, False, str(exc))
            )
    return results


def crawl_companies(companies: Iterable[str], limit: int, output_dir: str = "output") -> List[CrawlResult]:
    results: List[CrawlResult] = []
    for company in companies:
        results.extend(crawl_company(company, limit, output_dir))
    return results


def crawl_new_since(
    company: str,
    since: str,
    output_dir: str = "output",
    state_path: Optional[str] = None,
    page_size: int = 20,
    max_pages: int = 50,
) -> List[CrawlResult]:
    if company == "all":
        results: List[CrawlResult] = []
        for name in company_names():
            results.extend(crawl_new_since(name, since, output_dir, state_path, page_size, max_pages))
        return results
    adapter_cls = ADAPTERS.get(company)
    if not adapter_cls:
        raise ValueError(f"Unknown company: {company}. Available: {', '.join(company_names())}")
    if page_size < 1:
        raise ValueError("page_size must be >= 1")

    since_dt = parse_since_date(since)
    adapter = adapter_cls(HttpClient())
    store = HtmlStore(output_dir)
    state = CrawlState(state_path or str(Path(output_dir) / ".jdclaw_state.json"))
    results: List[CrawlResult] = []
    require_posted_at = getattr(adapter, "reliable_posted_at", True)

    for page in range(1, max_pages + 1):
        try:
            jobs = list(unique_jobs(adapter.list_jobs_page(page, page_size)))
        except Exception as exc:
            results.append(
                CrawlResult(company, "LIST", f"job list page {page}", "", None, False, str(exc))
            )
            break
        if not jobs:
            break

        page_had_dated_jobs = False
        page_had_new_jobs = False
        for job in jobs:
            try:
                job = adapter.hydrate_job(job)
            except Exception as exc:
                results.append(
                    CrawlResult(job.company, job.job_id, job.title, job.url, None, False, str(exc))
                )
                continue
            job_dt = iso_to_datetime(job.posted_at)
            if job_dt is None:
                if require_posted_at:
                    continue
                page_had_new_jobs = True
            else:
                page_had_dated_jobs = True
            if job_dt is not None and job_dt < since_dt:
                continue
            if job_dt is not None:
                page_had_new_jobs = True
            if store.exists(job):
                state.mark_seen(job.company, job.job_id)
                continue
            if state.has_seen(job.company, job.job_id):
                continue
            result = _save_job(adapter, store, job)
            results.append(result)
            if result.ok:
                state.mark_seen(job.company, job.job_id)

        state.save()
        if require_posted_at and not page_had_dated_jobs:
            break
        if not page_had_new_jobs:
            break
    return results


def crawl_incremental(
    company: str,
    output_dir: str = "output",
    state_path: Optional[str] = None,
    page_size: int = 20,
    max_pages: int = 50,
    limit: Optional[int] = None,
) -> List[CrawlResult]:
    if company == "all":
        results: List[CrawlResult] = []
        for name in company_names():
            remaining = None if limit is None else limit - len(results)
            if remaining is not None and remaining <= 0:
                break
            results.extend(
                crawl_incremental(name, output_dir, state_path, page_size, max_pages, remaining)
            )
        return results
    adapter_cls = ADAPTERS.get(company)
    if not adapter_cls:
        raise ValueError(f"Unknown company: {company}. Available: {', '.join(company_names())}")
    if page_size < 1:
        raise ValueError("page_size must be >= 1")
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")

    adapter = adapter_cls(HttpClient())
    store = HtmlStore(output_dir)
    state = CrawlState(state_path or str(Path(output_dir) / ".jdclaw_state.json"))
    results: List[CrawlResult] = []
    seen_in_run = set()

    for page in range(1, max_pages + 1):
        try:
            jobs = list(unique_jobs(adapter.list_jobs_page(page, page_size)))
        except Exception as exc:
            results.append(
                CrawlResult(company, "LIST", f"job list page {page}", "", None, False, str(exc))
            )
            break
        if not jobs:
            break

        for job in jobs:
            key = (job.company, job.job_id)
            if key in seen_in_run:
                continue
            seen_in_run.add(key)

            if store.exists(job):
                state.mark_seen(job.company, job.job_id)
                continue
            if state.has_seen(job.company, job.job_id):
                continue

            result = _save_job(adapter, store, job)
            results.append(result)
            if result.ok:
                state.mark_seen(job.company, job.job_id)
                if limit is not None and len([item for item in results if item.ok]) >= limit:
                    state.save()
                    return results

        state.save()
    return results


def _save_job(adapter, store: HtmlStore, job: Job) -> CrawlResult:
    try:
        html = adapter.fetch_job_html(job)
        output_path = store.save(job, html)
        return CrawlResult(job.company, job.job_id, job.title, job.url, output_path, True)
    except Exception as exc:
        return CrawlResult(job.company, job.job_id, job.title, job.url, None, False, str(exc))
