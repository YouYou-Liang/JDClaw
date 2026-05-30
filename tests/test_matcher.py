from jdclaw.matcher import (
    categorize_job,
    classify_employment_type,
    filter_jobs,
    load_jobs,
    local_shortlist,
    match_resume_to_jobs,
    paginate,
    _match_prompt,
)


def test_load_jobs_categorizes_and_filters(tmp_path):
    job_dir = tmp_path / "output" / "bytedance" / "产品经理-1"
    job_dir.mkdir(parents=True)
    (job_dir / "parsed.json").write_text(
        """
{
  "title": "电商产品经理",
  "company": "bytedance",
  "summary": "负责商家体验和物流履约",
  "responsibilities": ["用户调研", "数据分析"],
  "requirements": ["熟悉 SQL"],
  "skills": ["SQL", "产品设计"],
  "experience": "实习",
  "education": "本科"
}
""",
        encoding="utf-8",
    )

    jobs = load_jobs(str(tmp_path / "output"))

    assert len(jobs) == 1
    assert jobs[0].category == "产品"
    assert filter_jobs(jobs, company="bytedance") == jobs
    assert filter_jobs(jobs, category="产品") == jobs
    assert filter_jobs(jobs, employment_type="实习") == jobs
    assert filter_jobs(jobs, employment_type="正式") == []
    assert filter_jobs(jobs, query="物流") == jobs
    assert filter_jobs(jobs, query="硬件") == []


def test_categorize_job_falls_back_to_other():
    assert categorize_job({"title": "秘书", "summary": "行政支持"}) == "其他"


def test_classify_employment_type():
    assert classify_employment_type({"title": "产品经理实习生"}) == "实习"
    assert classify_employment_type({"title": "产品经理", "job_type": "全职"}) == "正式"


def test_paginate_bounds_page_size():
    data = paginate(list(range(150)), page=1, page_size=500)

    assert len(data["items"]) == 100
    assert data["total"] == 150
    assert data["total_pages"] == 2


def test_local_shortlist_prioritizes_resume_terms(tmp_path):
    product_dir = tmp_path / "output" / "a" / "产品-1"
    backend_dir = tmp_path / "output" / "b" / "后端-2"
    product_dir.mkdir(parents=True)
    backend_dir.mkdir(parents=True)
    (product_dir / "parsed.json").write_text(
        '{"title":"电商产品经理","company":"a","summary":"B端商家物流履约数据分析","skills":["SQL"]}',
        encoding="utf-8",
    )
    (backend_dir / "parsed.json").write_text(
        '{"title":"后台开发工程师","company":"b","summary":"Java Go 服务开发","skills":["Java","Go"]}',
        encoding="utf-8",
    )
    resume = {"candidate_profile": {"target_roles": ["产品经理"]}, "skills": ["SQL", "用户调研"]}

    shortlist = local_shortlist(resume, load_jobs(str(tmp_path / "output")), limit=2)

    assert shortlist[0]["title"] == "电商产品经理"
    assert shortlist[0]["local_score"] > shortlist[1]["local_score"]


def test_local_shortlist_penalizes_senior_experience_requirements(tmp_path):
    intern_dir = tmp_path / "output" / "a" / "实习-1"
    expert_dir = tmp_path / "output" / "a" / "专家-2"
    senior_dir = tmp_path / "output" / "a" / "三年-3"
    intern_dir.mkdir(parents=True)
    expert_dir.mkdir(parents=True)
    senior_dir.mkdir(parents=True)
    (intern_dir / "parsed.json").write_text(
        '{"title":"电商产品经理实习生","company":"a","summary":"商家体验 数据分析","skills":["SQL"]}',
        encoding="utf-8",
    )
    (expert_dir / "parsed.json").write_text(
        '{"title":"电商产品解决方案专家","company":"a","summary":"商家体验 数据分析","skills":["SQL"]}',
        encoding="utf-8",
    )
    (senior_dir / "parsed.json").write_text(
        '{"title":"电商产品经理","company":"a","summary":"商家体验 数据分析","requirements":["3年以上产品经验"],"skills":["SQL"]}',
        encoding="utf-8",
    )
    resume = {"candidate_profile": {"stage": "秋招学生", "target_roles": ["产品经理"]}}

    shortlist = local_shortlist(resume, load_jobs(str(tmp_path / "output")), limit=3)

    assert shortlist[0]["title"] == "电商产品经理实习生"
    penalties = {item["title"]: item["experience_penalty"] for item in shortlist}
    assert penalties["电商产品解决方案专家"] >= 8
    assert penalties["电商产品经理"] >= 8


def test_local_shortlist_does_not_penalize_matching_experience_years(tmp_path):
    senior_dir = tmp_path / "output" / "a" / "资深-1"
    senior_dir.mkdir(parents=True)
    (senior_dir / "parsed.json").write_text(
        '{"title":"资深算法工程师","company":"a","summary":"推荐 搜索 模型训练","requirements":["5年以上算法经验"],"skills":["Python","PyTorch"]}',
        encoding="utf-8",
    )
    resume = {
        "candidate_profile": {
            "target_roles": ["算法工程师"],
            "experience_summary": "6年以上推荐算法工作经验",
        },
        "skills": ["Python", "PyTorch", "推荐"],
    }

    shortlist = local_shortlist(resume, load_jobs(str(tmp_path / "output")), limit=1)

    assert shortlist[0]["experience_penalty"] == 0
    assert shortlist[0]["candidate_experience_years"] == 6


def test_local_shortlist_supports_algorithm_candidates(tmp_path):
    algorithm_dir = tmp_path / "output" / "a" / "算法-1"
    product_dir = tmp_path / "output" / "a" / "产品-2"
    algorithm_dir.mkdir(parents=True)
    product_dir.mkdir(parents=True)
    (algorithm_dir / "parsed.json").write_text(
        '{"title":"推荐算法工程师实习生","company":"a","summary":"机器学习 推荐 模型训练","skills":["Python","PyTorch"]}',
        encoding="utf-8",
    )
    (product_dir / "parsed.json").write_text(
        '{"title":"产品经理实习生","company":"a","summary":"用户研究 产品设计","skills":["SQL"]}',
        encoding="utf-8",
    )
    resume = {"candidate_profile": {"target_roles": ["算法工程师"]}, "skills": ["机器学习", "Python", "PyTorch"]}

    shortlist = local_shortlist(resume, load_jobs(str(tmp_path / "output")), limit=2)

    assert shortlist[0]["title"] == "推荐算法工程师实习生"


def test_local_shortlist_adds_small_recency_boost(tmp_path):
    old_dir = tmp_path / "output" / "a" / "旧岗位"
    new_dir = tmp_path / "output" / "a" / "新岗位"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)
    old_dir.joinpath("parsed.json").write_text(
        '{"title":"电商产品经理","company":"a","summary":"商家体验 数据分析","skills":["SQL"],"posted_at":"2026-04-01T00:00:00+00:00"}',
        encoding="utf-8",
    )
    new_dir.joinpath("parsed.json").write_text(
        '{"title":"电商产品经理","company":"a","summary":"商家体验 数据分析","skills":["SQL"],"posted_at":"2026-05-01T00:00:00+00:00"}',
        encoding="utf-8",
    )

    shortlist = local_shortlist({"skills": ["SQL"]}, load_jobs(str(tmp_path / "output")), limit=2)

    boosts = {item["posted_at"]: item["recency_boost"] for item in shortlist}
    assert boosts["2026-05-01T00:00:00+00:00"] == 2.0
    assert boosts["2026-04-01T00:00:00+00:00"] == 1.0
    assert shortlist[0]["posted_at"] == "2026-05-01T00:00:00+00:00"
    assert shortlist[0]["local_base_score"] == shortlist[1]["local_base_score"]


def test_match_prompt_does_not_assume_product_manager_goal():
    prompt = _match_prompt(
        {"candidate_profile": {"target_roles": ["算法工程师"]}, "skills": ["机器学习"]},
        [],
    )

    assert "不要默认候选人想做产品经理" in prompt
    assert "不是产品经理经历" in prompt
    assert "判断候选人的工作经验阶段和大致年限" in prompt
    assert "机械降分" in prompt
    assert "发布时间更新的岗位小幅加权" in prompt
    assert "产品经理实习目标" not in prompt


def test_match_resume_to_jobs_sorts_and_enriches_matches(tmp_path, monkeypatch):
    class FakeHttpClient:
        def post_json(self, url, payload, headers):
            return {
                "choices": [
                    {
                        "message": {
                            "content": """
{
  "best_matches": [
    {"rank": 1, "score": 70, "company": "a", "title": "低分岗位", "jd_path": "missing"},
    {"rank": 2, "score": 95, "company": "a", "title": "电商产品经理", "jd_path": "%s"}
  ]
}
"""
                            % product_path
                        }
                    }
                ]
            }

    product_dir = tmp_path / "output" / "a" / "产品-1"
    product_dir.mkdir(parents=True)
    product_path = product_dir / "parsed.json"
    product_path.write_text(
        '{"title":"电商产品经理","company":"a","summary":"商家体验","skills":["SQL"]}',
        encoding="utf-8",
    )
    jobs = load_jobs(str(tmp_path / "output"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    report = match_resume_to_jobs({"skills": ["SQL"]}, jobs, http_client=FakeHttpClient())

    matches = report["deepseek_match"]["best_matches"]
    assert matches[0]["score"] == 95
    assert matches[0]["rank"] == 1
    assert matches[0]["job_id"] == jobs[0].id
