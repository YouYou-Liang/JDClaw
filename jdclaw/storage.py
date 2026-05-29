from pathlib import Path

from .models import Job
from .utils import safe_slug, write_text


class HtmlStore:
    def __init__(self, output_dir: str) -> None:
        self.output_dir = Path(output_dir)

    def save(self, job: Job, html: str) -> Path:
        folder_name = safe_slug(f"{job.title}-{job.job_id}", fallback=job.job_id or "job")
        path = self.output_dir / job.company / folder_name / "content.html"
        write_text(path, html)
        return path
