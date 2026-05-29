from typing import Iterable, List

from .adapters import ADAPTERS, company_names
from .http import HttpClient
from .models import CrawlResult
from .storage import HtmlStore
from .utils import unique_jobs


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
