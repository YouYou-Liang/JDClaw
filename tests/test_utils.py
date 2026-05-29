from jdclaw.models import Job
from jdclaw.state import CrawlState
from jdclaw.storage import HtmlStore
from jdclaw.utils import (
    date_text_to_iso,
    iso_to_datetime,
    parse_since_date,
    safe_slug,
    timestamp_to_iso,
    unique_jobs,
)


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
    store = HtmlStore(str(tmp_path))
    path = store.save(job, "<h1>hello</h1>")
    assert path.name == "content.html"
    assert path.read_text(encoding="utf-8") == "<h1>hello</h1>"
    assert store.path_for(job) == path
    assert store.exists(job)


def test_timestamp_to_iso_handles_milliseconds():
    assert timestamp_to_iso(1777545240272).startswith("2026-")
    assert iso_to_datetime(timestamp_to_iso(1777545240272)) is not None


def test_parse_since_date_starts_at_china_midnight():
    parsed = parse_since_date("2026-05-01")
    assert parsed.isoformat() == "2026-04-30T16:00:00+00:00"


def test_date_text_to_iso_parses_chinese_date_as_china_time():
    assert date_text_to_iso("发布时间：2026年5月15日") == "2026-05-14T16:00:00+00:00"


def test_crawl_state_persists_seen_jobs(tmp_path):
    path = tmp_path / "state.json"
    state = CrawlState(str(path))
    state.mark_seen("bytedance", "123")
    state.save()
    loaded = CrawlState(str(path))
    assert loaded.has_seen("bytedance", "123")
    assert not loaded.has_seen("bytedance", "456")
