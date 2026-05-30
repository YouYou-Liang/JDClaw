import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .crawler import crawl_company, crawl_incremental, crawl_new_since
from .deepseek import DEFAULT_DEEPSEEK_MODEL
from .matcher import filter_jobs, load_jobs, match_resume_to_jobs, paginate
from .parser import parse_job_path, parse_output
from .resume import analyze_resume_file as analyze_resume_file_impl
from .resume import analyze_resume_text as analyze_resume_text_impl
from .tailor import tailor_resume_for_jd as tailor_resume_for_jd_impl
from .utils import write_text


def crawl_jobs(
    *,
    company: str,
    limit: Optional[int] = None,
    since: str = "",
    incremental: bool = False,
    output_dir: str = "output",
    state_path: str = "",
    page_size: int = 20,
    max_pages: int = 50,
) -> Dict[str, Any]:
    if incremental and since:
        raise ValueError("incremental cannot be used with since")
    if incremental:
        results = crawl_incremental(
            company,
            output_dir,
            state_path=state_path or None,
            page_size=page_size,
            max_pages=max_pages,
            limit=limit,
        )
    elif since:
        results = crawl_new_since(
            company,
            since,
            output_dir,
            state_path=state_path or None,
            page_size=page_size,
            max_pages=max_pages,
        )
    else:
        if limit is None:
            raise ValueError("limit is required unless since or incremental is provided")
        results = crawl_company(company, limit, output_dir)
    items = [_clean(item) for item in results]
    return {
        "ok_count": sum(1 for item in results if item.ok),
        "error_count": sum(1 for item in results if not item.ok),
        "results": items,
    }


def parse_jobs(
    *,
    output_dir: str = "output",
    company: str = "",
    path: str = "",
    overwrite: bool = False,
    model: str = DEFAULT_DEEPSEEK_MODEL,
) -> Dict[str, Any]:
    if path and company:
        raise ValueError("path cannot be used with company")
    if path:
        results = [parse_job_path(path, overwrite=overwrite, model=model)]
    else:
        results = parse_output(
            output_dir,
            company=company or None,
            overwrite=overwrite,
            model=model,
        )
    return {
        "ok_count": sum(1 for item in results if item.ok),
        "skipped_count": sum(1 for item in results if item.skipped),
        "error_count": sum(1 for item in results if not item.ok),
        "results": [_clean(item) for item in results],
    }


def list_jobs(
    *,
    output_dir: str = "output",
    company: str = "",
    category: str = "",
    employment_type: str = "",
    query: str = "",
    page: int = 1,
    page_size: int = 12,
) -> Dict[str, Any]:
    jobs = load_jobs(output_dir)
    filtered = filter_jobs(
        jobs,
        company=company,
        category=category,
        employment_type=employment_type,
        query=query,
    )
    return paginate([job.as_dict() for job in filtered], page=page, page_size=page_size)


def get_job(*, job_id: str, output_dir: str = "output") -> Dict[str, Any]:
    for job in load_jobs(output_dir):
        if job.id == job_id:
            return job.as_dict()
    raise ValueError(f"job not found: {job_id}")


def analyze_resume_text(
    *,
    text: str,
    model: str = DEFAULT_DEEPSEEK_MODEL,
) -> Dict[str, Any]:
    return analyze_resume_text_impl(text, model=model)


def analyze_resume_file(
    *,
    path: str,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    upload_dir: str = "resume_uploads",
    save: bool = True,
) -> Dict[str, Any]:
    analysis = analyze_resume_file_impl(Path(path), model=model)
    if save:
        run_dir = Path(upload_dir) / Path(path).stem
        run_dir.mkdir(parents=True, exist_ok=True)
        output_path = run_dir / "resume_analysis.json"
        write_text(output_path, json.dumps(analysis, ensure_ascii=False, indent=2) + "\n")
        analysis["analysis_path"] = str(output_path)
        analysis["run_id"] = run_dir.name
    return analysis


def match_resume(
    *,
    resume_analysis: Optional[Dict[str, Any]] = None,
    resume_path: str = "",
    run_id: str = "",
    output_dir: str = "output",
    upload_dir: str = "resume_uploads",
    model: str = DEFAULT_DEEPSEEK_MODEL,
    company: str = "",
    category: str = "",
    employment_type: str = "",
    query: str = "",
) -> Dict[str, Any]:
    analysis = resume_analysis
    if not isinstance(analysis, dict) and resume_path:
        analysis = analyze_resume_file_impl(Path(resume_path), model=model).get("analysis")
    if not isinstance(analysis, dict) and run_id:
        analysis_path = Path(upload_dir) / run_id / "resume_analysis.json"
        if not analysis_path.exists():
            raise ValueError(f"resume analysis not found for run_id: {run_id}")
        analysis = json.loads(analysis_path.read_text(encoding="utf-8")).get("analysis")
    if not isinstance(analysis, dict):
        raise ValueError("resume_analysis, resume_path, or run_id is required")

    jobs = filter_jobs(
        load_jobs(output_dir),
        company=company,
        category=category,
        employment_type=employment_type,
        query=query,
    )
    if not jobs:
        raise ValueError("当前筛选条件下没有可匹配的 JD")
    report = match_resume_to_jobs(analysis, jobs, model=model)
    report["match_filters"] = {
        "company": company,
        "category": category,
        "employment_type": employment_type,
        "q": query,
    }
    if run_id:
        report_path = Path(upload_dir) / run_id / "match_report.json"
        write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        report["report_path"] = str(report_path)
    return report


def tailor_resume_for_jd(
    *,
    resume_text: str = "",
    resume_path: str = "",
    resume_analysis: Optional[Dict[str, Any]] = None,
    job_id: str = "",
    job_path: str = "",
    output_dir: str = "output",
    model: str = DEFAULT_DEEPSEEK_MODEL,
) -> Dict[str, Any]:
    return tailor_resume_for_jd_impl(
        resume_text=resume_text,
        resume_path=resume_path or None,
        resume_analysis=resume_analysis,
        job_id=job_id,
        job_path=job_path,
        output_dir=output_dir,
        model=model,
    )


def _clean(value: Any) -> Any:
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value
