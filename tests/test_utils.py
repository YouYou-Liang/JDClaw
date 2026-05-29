from jdclaw.models import Job
from jdclaw.storage import HtmlStore
from jdclaw.utils import safe_slug, unique_jobs


def test_safe_slug_keeps_chinese_and_removes_unsafe_chars():
    assert safe_slug(" 后端开发/AI Agent: 123 ") == "后端开发-ai-agent-123"


def test_unique_jobs_deduplicates_by_company_id_url():
    jobs = [
        Job("a", "1", "x", "u", {}),
        Job("a", "1", "x", "u", {}),
        Job("a", "2", "x", "u2", {}),
    ]
    assert [job.job_id for job in unique_jobs(jobs)] == ["1", "2"]


def test_store_writes_content_html(tmp_path):
    job = Job("bytedance", "123", "算法工程师", "https://example.com", {})
    path = HtmlStore(str(tmp_path)).save(job, "<h1>hello</h1>")
    assert path.name == "content.html"
    assert path.read_text(encoding="utf-8") == "<h1>hello</h1>"
