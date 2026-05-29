import io

import pytest

flask = pytest.importorskip("flask")

from jdclaw.webapp import create_app


def test_jobs_api_paginates_and_filters(tmp_path):
    job_dir = tmp_path / "output" / "alibaba" / "产品-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"电商产品经理","company":"alibaba","summary":"商家体验","skills":["SQL"]}',
        encoding="utf-8",
    )
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.get("/api/jobs?page=1&page_size=1&category=产品&q=商家")

    assert response.status_code == 200
    data = response.get_json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "电商产品经理"


def test_resume_upload_requires_pdf(tmp_path):
    app = create_app(output_dir=str(tmp_path / "output"), upload_dir=str(tmp_path / "uploads"))
    client = app.test_client()

    response = client.post(
        "/api/resumes/analyze",
        data={"resume": (io.BytesIO(b"hello"), "resume.txt")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert "PDF" in response.get_json()["error"]
