from pathlib import Path

from jdclaw import crawler
from jdclaw.adapters.alibaba import AlibabaAdapter, _category_values, _select_current_batch_id
from jdclaw.adapters.base import Adapter
from jdclaw.adapters.bytedance import BytedanceAdapter, _campus_category_ids, _campus_project_ids
from jdclaw.models import Job


class MixedDateAdapter(Adapter):
    company = "mixed"

    pages = {
        1: [
            Job("mixed", "old-1", "Old 1", "https://example.com/old-1", {}, "2026-04-30T00:00:00+00:00"),
            Job("mixed", "new-1", "New 1", "https://example.com/new-1", {}, "2026-05-02T00:00:00+00:00"),
        ],
        2: [
            Job("mixed", "new-2", "New 2", "https://example.com/new-2", {}, "2026-05-03T00:00:00+00:00"),
        ],
        3: [
            Job("mixed", "old-2", "Old 2", "https://example.com/old-2", {}, "2026-04-29T00:00:00+00:00"),
        ],
    }

    def list_jobs(self, limit):
        return self.pages[1][:limit]

    def list_jobs_page(self, page, page_size):
        return self.pages.get(page, [])[:page_size]

    def fetch_job_html(self, job):
        return f"<h1>{job.title}</h1>"


class IncrementalAdapter(Adapter):
    company = "incremental"

    pages = {
        1: [
            Job("incremental", "existing", "Existing", "https://example.com/existing", {}),
            Job("incremental", "new-1", "New 1", "https://example.com/new-1", {}),
        ],
        2: [
            Job("incremental", "new-1", "New 1", "https://example.com/new-1", {}),
            Job("incremental", "new-2", "New 2", "https://example.com/new-2", {}),
        ],
    }

    def list_jobs(self, limit):
        return self.pages[1][:limit]

    def list_jobs_page(self, page, page_size):
        return self.pages.get(page, [])[:page_size]

    def fetch_job_html(self, job):
        return f"<h1>{job.title}</h1>"


class UndatedIncrementalSinceAdapter(Adapter):
    company = "undated"
    reliable_posted_at = False

    pages = {
        1: [
            Job("undated", "new-1", "New 1", "https://example.com/new-1", {}),
        ],
        2: [
            Job("undated", "new-2", "New 2", "https://example.com/new-2", {}),
        ],
    }

    def list_jobs(self, limit):
        return self.pages[1][:limit]

    def list_jobs_page(self, page, page_size):
        return self.pages.get(page, [])[:page_size]

    def fetch_job_html(self, job):
        return f"<h1>{job.title}</h1>"


def test_crawl_new_since_continues_after_mixed_old_and_new_page(monkeypatch, tmp_path):
    monkeypatch.setitem(crawler.ADAPTERS, "mixed", MixedDateAdapter)

    results = crawler.crawl_new_since(
        "mixed",
        "2026-05-01",
        str(tmp_path),
        page_size=20,
        max_pages=5,
    )

    assert [result.job_id for result in results] == ["new-1", "new-2"]
    assert (Path(tmp_path) / "mixed" / "new-1-new-1" / "content.html").exists()
    assert (Path(tmp_path) / "mixed" / "new-2-new-2" / "content.html").exists()
    assert not (Path(tmp_path) / "mixed" / "old-2-old-2" / "content.html").exists()


def test_crawl_incremental_saves_only_unseen_jobs(monkeypatch, tmp_path):
    monkeypatch.setitem(crawler.ADAPTERS, "incremental", IncrementalAdapter)
    existing = Job("incremental", "existing", "Existing", "https://example.com/existing", {})
    crawler.HtmlStore(str(tmp_path)).save(existing, "<h1>existing</h1>")

    results = crawler.crawl_incremental(
        "incremental",
        str(tmp_path),
        page_size=20,
        max_pages=5,
    )

    assert [result.job_id for result in results] == ["new-1", "new-2"]
    assert (Path(tmp_path) / "incremental" / "existing-existing" / "content.html").exists()
    assert (Path(tmp_path) / "incremental" / "new-1-new-1" / "content.html").exists()
    assert (Path(tmp_path) / "incremental" / "new-2-new-2" / "content.html").exists()

    second_results = crawler.crawl_incremental(
        "incremental",
        str(tmp_path),
        page_size=20,
        max_pages=5,
    )
    assert second_results == []


def test_crawl_incremental_stops_at_limit(monkeypatch, tmp_path):
    monkeypatch.setitem(crawler.ADAPTERS, "incremental", IncrementalAdapter)

    results = crawler.crawl_incremental(
        "incremental",
        str(tmp_path),
        page_size=20,
        max_pages=5,
        limit=1,
    )

    assert [result.job_id for result in results] == ["existing"]
    assert (Path(tmp_path) / "incremental" / "existing-existing" / "content.html").exists()
    assert not (Path(tmp_path) / "incremental" / "new-1-new-1" / "content.html").exists()


def test_crawl_new_since_saves_undated_jobs_for_unreliable_date_adapter(monkeypatch, tmp_path):
    monkeypatch.setitem(crawler.ADAPTERS, "undated", UndatedIncrementalSinceAdapter)

    results = crawler.crawl_new_since(
        "undated",
        "2026-05-01",
        str(tmp_path),
        page_size=20,
        max_pages=5,
    )

    assert [result.job_id for result in results] == ["new-1", "new-2"]
    assert (Path(tmp_path) / "undated" / "new-1-new-1" / "content.html").exists()
    assert (Path(tmp_path) / "undated" / "new-2-new-2" / "content.html").exists()


def test_select_current_alibaba_batch_prefers_first_sequence_batch():
    payload = {
        "content": {
            "graduate": [{"id": 100000760001, "name": "阿里巴巴2027届应届生"}],
            "internship": [{"id": 100000560002, "name": "阿里巴巴日常实习生"}],
            "sequence": ["graduate", "internship"],
        }
    }

    assert _select_current_batch_id(payload) == 100000760001


def test_alibaba_category_filters_use_subcategories(monkeypatch):
    class RecordingHttp:
        def __init__(self):
            self.requests = []

        def get_text(self, _url):
            return ""

        def cookie_value(self, _name):
            return "csrf"

        def post_json(self, url, payload, params=None, headers=None):
            self.requests.append((url, payload, params, headers))
            if url.endswith("/searchCondition/listBatch"):
                return {"content": {"sequence": ["graduate"], "graduate": [{"id": 100000760001}]}}
            if url.endswith("/searchCondition/list"):
                return {
                    "content": {
                        "searchItems": [
                            {"type": "category", "items": [{"value": "1"}, {"value": "11"}]}
                        ]
                    }
                }
            return {"content": {"datas": []}}

    monkeypatch.delenv("ALIBABA_CAMPUS_CATEGORIES", raising=False)
    http = RecordingHttp()

    AlibabaAdapter(http).list_jobs_page(1, 10)

    search_payloads = [
        payload for url, payload, _params, _headers in http.requests if url.endswith("/position/search")
    ]
    assert [payload["subCategories"] for payload in search_payloads] == ["1", "11"]


def test_alibaba_category_values_from_search_conditions():
    payload = {
        "content": {
            "searchItems": [
                {"type": "workCity", "items": [{"value": "杭州"}]},
                {"type": "category", "items": [{"label": "产品类", "value": "1"}]},
            ]
        }
    }

    assert _category_values(payload) == ["1"]


def test_bytedance_uses_campus_headers_and_optional_project_ids(monkeypatch):
    class RecordingHttp:
        def __init__(self):
            self.payload = None
            self.headers = None
            self.params = None

        def post_json(self, _url, payload, headers=None, params=None):
            self.payload = payload
            self.headers = headers
            self.params = params
            return {"data": {"job_post_list": []}}

    monkeypatch.setenv("BYTEDANCE_CAMPUS_PROJECT_IDS", "7649336829398468869, 7624064258157889845")
    http = RecordingHttp()

    BytedanceAdapter(http).list_jobs_page(1, 10)

    assert _campus_project_ids() == ["7649336829398468869", "7624064258157889845"]
    assert http.payload["subject_id_list"] == ["7649336829398468869", "7624064258157889845"]
    assert http.params["subject_id_list"] == "7649336829398468869,7624064258157889845"
    assert http.headers["Portal-Channel"] == "campus"
    assert http.headers["Portal-Platform"] == "pc"
    assert http.headers["website-path"] == "campus"


def test_bytedance_uses_optional_category_ids(monkeypatch):
    class RecordingHttp:
        def __init__(self):
            self.payload = None
            self.params = None

        def post_json(self, _url, payload, headers=None, params=None):
            self.payload = payload
            self.params = params
            return {"data": {"job_post_list": []}}

    category_ids = "6704215864629004552, 6704215864591255820"
    monkeypatch.setenv("BYTEDANCE_CAMPUS_CATEGORY_IDS", category_ids)
    http = RecordingHttp()

    BytedanceAdapter(http).list_jobs_page(1, 10)

    assert _campus_category_ids() == ["6704215864629004552", "6704215864591255820"]
    assert http.payload["job_category_id_list"] == ["6704215864629004552", "6704215864591255820"]
    assert http.params["job_category_id_list"] == "6704215864629004552,6704215864591255820"


def test_bytedance_defaults_to_current_campus_project(monkeypatch):
    monkeypatch.delenv("BYTEDANCE_CAMPUS_PROJECT_IDS", raising=False)

    assert _campus_project_ids() == ["7649336829398468869"]


def test_bytedance_defaults_to_all_categories(monkeypatch):
    monkeypatch.delenv("BYTEDANCE_CAMPUS_CATEGORY_IDS", raising=False)

    assert _campus_category_ids() == []
