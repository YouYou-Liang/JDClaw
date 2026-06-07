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


def test_index_links_to_agent_page(tmp_path):
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.get("/")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'href="/agent"' in html
    assert "打开 Agent 对话" in html


def test_agent_page_has_resume_and_experience_uploads(tmp_path):
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.get("/agent")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "resumeFile" in html
    assert "experienceFiles" in html
    assert "/api/agent/chat" in html


def test_agent_uploads_resume_and_multiple_experience_files(tmp_path, monkeypatch):
    def fake_extract_resume_text(path):
        return f"文本:{path.name}"

    monkeypatch.setattr("jdclaw.webapp.extract_resume_text", fake_extract_resume_text)
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    resume_response = client.post(
        "/api/agent/resume",
        data={"resume": (io.BytesIO(b"docx"), "resume.docx")},
        content_type="multipart/form-data",
    )
    assert resume_response.status_code == 200
    session_id = resume_response.get_json()["session_id"]

    experience_response = client.post(
        "/api/agent/experiences",
        data={
            "session_id": session_id,
            "experiences": [
                (io.BytesIO(b"one"), "interview-1.docx"),
                (io.BytesIO(b"two"), "interview-2.pdf"),
            ],
        },
        content_type="multipart/form-data",
    )

    assert experience_response.status_code == 200
    data = experience_response.get_json()
    assert data["session_id"] == session_id
    assert [item["filename"] for item in data["files"]] == ["interview-1.docx", "interview-2.pdf"]
    session_dir = tmp_path / "uploads" / "agent_sessions" / session_id
    assert "文本:resume.docx" in (session_dir / "resume_text.txt").read_text(encoding="utf-8")
    experience_text = (session_dir / "experience_text.txt").read_text(encoding="utf-8")
    assert "文本:interview-1.docx" in experience_text
    assert "文本:interview-2.pdf" in experience_text


def test_agent_chat_uses_uploaded_resume_and_experiences(tmp_path, monkeypatch):
    session_dir = tmp_path / "uploads" / "agent_sessions" / "session-1"
    session_dir.mkdir(parents=True)
    (session_dir / "resume_text.txt").write_text("原简历：推荐系统项目", encoding="utf-8")
    (session_dir / "experience_text.txt").write_text("面试记录：AB 实验提升转化", encoding="utf-8")
    seen = {}

    class FakeDeepSeekClient:
        def __init__(self, *, model):
            seen["model"] = model

        def chat_message(self, messages, *, max_tokens):
            seen["messages"] = messages
            seen["max_tokens"] = max_tokens
            return {"content": "改写后的简历段落"}

    monkeypatch.setattr("jdclaw.webapp.DeepSeekClient", FakeDeepSeekClient)
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"), model="test-model")
    client = app.test_client()

    response = client.post(
        "/api/agent/chat",
        json={"session_id": "session-1", "message": "帮我修改项目经历"},
    )

    assert response.status_code == 200
    assert response.get_json()["answer"] == "改写后的简历段落"
    context = seen["messages"][1]["content"]
    assert "原简历：推荐系统项目" in context
    assert "面试记录：AB 实验提升转化" in context
    assert seen["messages"][-1]["content"] == "帮我修改项目经历"
    assert (session_dir / "chat_history.json").exists()
