from jdclaw.matcher import categorize_job, filter_jobs, load_jobs, local_shortlist, paginate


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
    assert filter_jobs(jobs, query="物流") == jobs
    assert filter_jobs(jobs, query="硬件") == []


def test_categorize_job_falls_back_to_other():
    assert categorize_job({"title": "秘书", "summary": "行政支持"}) == "其他"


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
