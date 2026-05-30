import io

import pytest

flask = pytest.importorskip("flask")

from jdclaw.webapp import create_app


def test_jobs_api_paginates_and_filters(tmp_path):
    job_dir = tmp_path / "output" / "alibaba" / "产品-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"电商产品经理实习生","company":"alibaba","summary":"商家体验","skills":["SQL"]}',
        encoding="utf-8",
    )
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.get("/api/jobs?page=1&page_size=1&category=产品&employment_type=实习&q=商家")

    assert response.status_code == 200
    data = response.get_json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "电商产品经理实习生"
    assert data["items"][0]["company_key"] == "alibaba"
    assert data["items"][0]["company_label"] == "阿里巴巴"
    assert data["items"][0]["employment_type"] == "实习"


def test_meta_deduplicates_company_options(tmp_path):
    for company, folder, title in [
        ("bytedance", "bytedance", "产品经理"),
        ("ByteDance", "byte", "数据产品"),
        ("字节跳动", "douyin", "策略运营"),
    ]:
        job_dir = tmp_path / "output" / folder / title
        job_dir.mkdir(parents=True)
        (job_dir / "parsed.json").write_text(
            '{"title":"%s","company":"%s","summary":"x"}' % (title, company),
            encoding="utf-8",
        )
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    meta = client.get("/api/meta").get_json()
    jobs = client.get("/api/jobs?company=bytedance").get_json()

    assert meta["companies"] == [{"key": "bytedance", "label": "字节跳动"}]
    assert meta["employment_types"] == ["实习", "正式"]
    assert jobs["total"] == 3


def test_job_detail_page_loads(tmp_path):
    job_dir = tmp_path / "output" / "tencent" / "产品-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"产品策划","company":"Tencent","summary":"用户体验"}',
        encoding="utf-8",
    )
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()
    job = client.get("/api/jobs").get_json()["items"][0]

    response = client.get(f"/jobs/{job['id']}")

    assert response.status_code == 200
    assert "返回 JD 列表" in response.get_data(as_text=True)


def test_index_mentions_filtered_resume_matching(tmp_path):
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.get("/")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "筛选后的所有岗位" in html
    assert "支持提交 PDF 或 Word" not in html
    assert "selectedFile" in html


def test_matches_api_uses_current_filters(tmp_path, monkeypatch):
    product_dir = tmp_path / "output" / "alibaba" / "产品-1"
    backend_dir = tmp_path / "output" / "tencent" / "后端-2"
    product_dir.mkdir(parents=True)
    backend_dir.mkdir(parents=True)
    (product_dir / "parsed.json").write_text(
        '{"title":"电商产品经理实习生","company":"alibaba","summary":"商家体验","skills":["SQL"]}',
        encoding="utf-8",
    )
    (backend_dir / "parsed.json").write_text(
        '{"title":"后端开发工程师","company":"tencent","summary":"Java 服务开发","skills":["Java"]}',
        encoding="utf-8",
    )

    def fake_match_resume_to_jobs(resume_analysis, jobs, *, model, **kwargs):
        selected = list(jobs)
        return {
            "jd_count": len(selected),
            "shortlist_count": len(selected),
            "model": model,
            "local_shortlist": [],
            "deepseek_match": {"best_matches": [{"title": job.title} for job in selected]},
        }

    monkeypatch.setattr("jdclaw.webapp.match_resume_to_jobs", fake_match_resume_to_jobs)
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.post(
        "/api/matches",
        json={
            "resume_analysis": {"target": "产品经理"},
            "company": "alibaba",
            "category": "产品",
            "employment_type": "实习",
            "q": "商家",
        },
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["jd_count"] == 1
    assert data["deepseek_match"]["best_matches"] == [{"title": "电商产品经理实习生"}]
    assert data["match_filters"]["company"] == "alibaba"


def test_matches_api_prefers_inline_resume_analysis_over_run_id(tmp_path, monkeypatch):
    job_dir = tmp_path / "output" / "alibaba" / "产品-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"电商产品经理","company":"alibaba","summary":"商家体验"}',
        encoding="utf-8",
    )
    run_dir = tmp_path / "uploads" / "old-run"
    run_dir.mkdir(parents=True)
    (run_dir / "resume_analysis.json").write_text(
        '{"analysis":{"candidate_profile":{"name":"旧简历"}}}',
        encoding="utf-8",
    )
    seen = {}

    def fake_match_resume_to_jobs(resume_analysis, jobs, *, model, **kwargs):
        seen["resume_analysis"] = resume_analysis
        return {
            "jd_count": len(list(jobs)),
            "shortlist_count": 1,
            "model": model,
            "local_shortlist": [],
            "deepseek_match": {"best_matches": []},
        }

    monkeypatch.setattr("jdclaw.webapp.match_resume_to_jobs", fake_match_resume_to_jobs)
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.post(
        "/api/matches",
        json={
            "run_id": "old-run",
            "resume_analysis": {"candidate_profile": {"name": "新简历"}},
        },
    )

    assert response.status_code == 200
    assert seen["resume_analysis"]["candidate_profile"]["name"] == "新简历"


def test_resume_upload_requires_pdf_or_docx(tmp_path):
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.post(
        "/api/resumes/analyze",
        data={"resume": (io.BytesIO(b"hello"), "resume.txt")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert "PDF" in response.get_json()["error"]
    assert "Word" in response.get_json()["error"]


def test_resume_upload_accepts_docx(tmp_path, monkeypatch):
    def fake_analyze_resume_file(path, *, model):
        assert path.suffix == ".docx"
        return {"source_resume": path.name, "model": model, "analysis": {"name": "候选人"}}

    monkeypatch.setattr("jdclaw.webapp.analyze_resume_file", fake_analyze_resume_file)
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.post(
        "/api/resumes/analyze",
        data={"resume": (io.BytesIO(b"docx"), "resume.docx")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["analysis"]["source_resume"] == "resume.docx"
    assert data["analysis"]["analysis"] == {"name": "候选人"}
