from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class Job:
    company: str
    job_id: str
    title: str
    url: str
    raw: Dict[str, Any]
    posted_at: Optional[str] = None


@dataclass(frozen=True)
class CrawlResult:
    company: str
    job_id: str
    title: str
    url: str
    output_path: Optional[Path]
    ok: bool
    error: Optional[str] = None
