import json

from jdclaw.parser import parse_job_path, parse_output


class FakeDeepSeekClient:
    def __init__(self):
        self.calls = []

    def parse_jd(self, html, *, company="", job_id="", source_path="content.html"):
        self.calls.append((html, company, job_id, source_path))
        return {
            "title": "算法工程师",
            "company": company,
            "job_id": job_id,
            "summary": "开发算法能力",
            "responsibilities": ["建模"],
            "requirements": ["Python"],
            "skills": ["Python"],
            "language": "zh-CN",
        }


def test_parse_job_path_saves_parsed_json_next_to_content(tmp_path):
    job_dir = tmp_path / "output" / "alibaba" / "算法工程师-123"
    job_dir.mkdir(parents=True)
    (job_dir / "content.html").write_text("<h1>算法工程师</h1>", encoding="utf-8")
    client = FakeDeepSeekClient()

    result = parse_job_path(job_dir, client=client)

    assert result.ok
    assert not result.skipped
    assert result.output_path == job_dir / "parsed.json"
    saved = json.loads((job_dir / "parsed.json").read_text(encoding="utf-8"))
    assert saved["title"] == "算法工程师"
    assert saved["company"] == "alibaba"
    assert saved["job_id"] == "123"
    assert saved["source_html"] == "content.html"
    assert saved["model"] == "deepseek-v4-flash"
    assert saved["parsed_at"]
    assert client.calls == [("<h1>算法工程师</h1>", "alibaba", "123", "content.html")]


def test_parse_job_path_skips_existing_result(tmp_path):
    job_dir = tmp_path / "output" / "tencent" / "工程师-abc"
    job_dir.mkdir(parents=True)
    (job_dir / "content.html").write_text("<h1>工程师</h1>", encoding="utf-8")
    (job_dir / "parsed.json").write_text('{"title":"old"}\n', encoding="utf-8")
    client = FakeDeepSeekClient()

    result = parse_job_path(job_dir, client=client)

    assert result.ok
    assert result.skipped
    assert json.loads((job_dir / "parsed.json").read_text(encoding="utf-8"))["title"] == "old"
    assert client.calls == []


def test_parse_job_path_overwrites_existing_result(tmp_path):
    job_dir = tmp_path / "output" / "tencent" / "工程师-abc"
    job_dir.mkdir(parents=True)
    (job_dir / "content.html").write_text("<h1>工程师</h1>", encoding="utf-8")
    (job_dir / "parsed.json").write_text('{"title":"old"}\n', encoding="utf-8")
    client = FakeDeepSeekClient()

    result = parse_job_path(job_dir, overwrite=True, client=client)

    assert result.ok
    assert not result.skipped
    assert json.loads((job_dir / "parsed.json").read_text(encoding="utf-8"))["title"] == "算法工程师"
    assert len(client.calls) == 1


def test_parse_output_scans_company_directory(tmp_path):
    output_dir = tmp_path / "output"
    ali_dir = output_dir / "alibaba" / "算法工程师-123"
    tx_dir = output_dir / "tencent" / "工程师-abc"
    ali_dir.mkdir(parents=True)
    tx_dir.mkdir(parents=True)
    (ali_dir / "content.html").write_text("<h1>算法工程师</h1>", encoding="utf-8")
    (tx_dir / "content.html").write_text("<h1>工程师</h1>", encoding="utf-8")
    client = FakeDeepSeekClient()

    results = parse_output(str(output_dir), company="alibaba", client=client)

    assert [result.input_path for result in results] == [ali_dir / "content.html"]
    assert (ali_dir / "parsed.json").exists()
    assert not (tx_dir / "parsed.json").exists()
