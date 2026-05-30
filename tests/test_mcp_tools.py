import json

from jdclaw import mcp_tools


def test_list_jobs_tool_filters_and_paginates(tmp_path):
    job_dir = tmp_path / "output" / "alibaba" / "产品-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"电商产品经理实习生","company":"alibaba","summary":"商家体验","skills":["SQL"]}',
        encoding="utf-8",
    )

    result = mcp_tools.list_jobs(
        output_dir=str(tmp_path / "output"),
        company="alibaba",
        category="产品",
        employment_type="实习",
        query="商家",
        page=1,
        page_size=10,
    )

    assert result["total"] == 1
    assert result["items"][0]["title"] == "电商产品经理实习生"


def test_get_job_tool_returns_one_job(tmp_path):
    job_dir = tmp_path / "output" / "tencent" / "后端-2"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        '{"title":"后端开发工程师","company":"tencent","summary":"Java 服务开发"}',
        encoding="utf-8",
    )
    listed = mcp_tools.list_jobs(output_dir=str(tmp_path / "output"))

    job = mcp_tools.get_job(job_id=listed["items"][0]["id"], output_dir=str(tmp_path / "output"))

    assert job["title"] == "后端开发工程师"


def test_tailor_resume_for_jd_uses_target_job(tmp_path):
    job_dir = tmp_path / "output" / "a" / "算法-1"
    job_dir.mkdir(parents=True)
    parsed_path = job_dir / "parsed.json"
    parsed_path.write_text(
        '{"title":"推荐算法工程师实习生","company":"a","summary":"推荐 模型训练","skills":["Python"]}',
        encoding="utf-8",
    )

    class FakeClient:
        def chat(self, messages, *, response_format, max_tokens):
            assert "推荐算法工程师实习生" in messages[1]["content"]
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "tailored_resume_markdown": "# 简历",
                                    "change_summary": ["突出推荐算法"],
                                    "jd_keywords_used": ["Python"],
                                    "risks_or_missing_evidence": [],
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            }

    from jdclaw.tailor import tailor_resume_for_jd

    result = tailor_resume_for_jd(
        resume_text="熟悉 Python 和推荐系统",
        job_path=str(parsed_path),
        output_dir=str(tmp_path / "output"),
        client=FakeClient(),
    )

    assert result["tailored_resume_markdown"] == "# 简历"
    assert result["job_title"] == "推荐算法工程师实习生"
