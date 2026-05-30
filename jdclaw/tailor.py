import json
from pathlib import Path
from typing import Any, Dict, Optional

from .deepseek import DEFAULT_DEEPSEEK_MODEL, DeepSeekClient, DeepSeekError
from .matcher import JobRecord, load_jobs
from .resume import extract_resume_text


def tailor_resume_for_jd(
    *,
    resume_text: str = "",
    resume_path: Optional[str] = None,
    resume_analysis: Optional[Dict[str, Any]] = None,
    job_id: str = "",
    job_path: str = "",
    output_dir: str = "output",
    model: str = DEFAULT_DEEPSEEK_MODEL,
    client: Optional[DeepSeekClient] = None,
) -> Dict[str, Any]:
    text = resume_text.strip()
    if not text and resume_path:
        text = extract_resume_text(Path(resume_path))
    if not text and not isinstance(resume_analysis, dict):
        raise ValueError("resume_text, resume_path, or resume_analysis is required")

    job = _resolve_job(job_id=job_id, job_path=job_path, output_dir=output_dir)
    prompt = _tailor_prompt(
        resume_text=text,
        resume_analysis=resume_analysis or {},
        job=job,
    )
    llm = client or DeepSeekClient(model=model)
    response = llm.chat(
        [
            {
                "role": "system",
                "content": "你是资深中文简历顾问。请只输出合法 json，不要输出 markdown 代码块。",
            },
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
        max_tokens=8192,
    )
    from .deepseek import _message_content

    try:
        data = json.loads(_message_content(response))
    except json.JSONDecodeError as exc:
        raise DeepSeekError(f"DeepSeek returned invalid tailored resume JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise DeepSeekError("DeepSeek returned tailored resume JSON that is not an object")
    data.setdefault("job_id", job.id)
    data.setdefault("job_title", job.title)
    data.setdefault("company", job.company_label or job.company)
    return data


def _resolve_job(*, job_id: str, job_path: str, output_dir: str) -> JobRecord:
    jobs = load_jobs(output_dir)
    if job_path:
        normalized = str(Path(job_path))
        for job in jobs:
            if job.path == normalized or str(Path(job.path)) == normalized:
                return job
        raise ValueError(f"job_path not found: {job_path}")
    if job_id:
        for job in jobs:
            if job.id == job_id:
                return job
        raise ValueError(f"job_id not found: {job_id}")
    raise ValueError("job_id or job_path is required")


def _tailor_prompt(*, resume_text: str, resume_analysis: Dict[str, Any], job: JobRecord) -> str:
    schema = {
        "tailored_resume_markdown": "完整 Markdown 简历修改稿",
        "change_summary": ["具体改动说明"],
        "jd_keywords_used": ["从 JD 中自然融入的关键词"],
        "risks_or_missing_evidence": ["缺证据或不能夸大的点"],
    }
    return f"""请针对下面 JD 修改候选人的简历，输出严格合法 JSON。

输出 schema：
{json.dumps(schema, ensure_ascii=False, indent=2)}

要求：
1. 生成一份可直接阅读的 Markdown 简历修改稿，突出与 JD 最相关的经历、技能和量化结果；
2. 不要编造候选人没有提供的经历、公司、学历、时间、数字；
3. 可以重排、改写、压缩表达，也可以用“待补充：...”标记需要候选人补证据的位置；
4. JD 关键词要自然融入，不要堆砌；
5. 保持中文职业化表达。

JD：
{json.dumps(job.as_dict(), ensure_ascii=False, indent=2)}

简历分析 JSON：
{json.dumps(resume_analysis, ensure_ascii=False, indent=2)[:16000]}

原始简历文本：
{resume_text[:24000]}
"""
