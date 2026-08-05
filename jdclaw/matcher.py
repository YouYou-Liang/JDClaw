import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .deepseek import DEEPSEEK_CHAT_URL, DEFAULT_DEEPSEEK_MODEL, DeepSeekError, _message_content
from .http import HttpClient, HttpError
from .utils import iso_to_datetime


CATEGORIES = [
    "产品",
    "数据/商业分析",
    "运营/策略",
    "AI/大模型",
    "算法",
    "研发",
    "设计",
    "测试",
    "硬件",
    "安全",
    "其他",
]

EMPLOYMENT_TYPES = ["实习", "正式"]
DEFAULT_MATCH_SHORTLIST_LIMIT = 10
MATCH_RESUME_CHAR_LIMIT = 8000
MATCH_SHORTLIST_CHAR_LIMIT = 16000
MATCH_MAX_TOKENS = 4096


@dataclass(frozen=True)
class JobRecord:
    id: str
    path: str
    title: str
    company: str
    company_key: str
    company_label: str
    category: str
    summary: str
    responsibilities: List[str]
    requirements: List[str]
    skills: List[str]
    experience: str
    education: str
    location: str
    job_type: str
    employment_type: str
    posted_at: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "path": self.path,
            "title": self.title,
            "company": self.company,
            "company_key": self.company_key,
            "company_label": self.company_label,
            "category": self.category,
            "summary": self.summary,
            "responsibilities": self.responsibilities,
            "requirements": self.requirements,
            "skills": self.skills,
            "experience": self.experience,
            "education": self.education,
            "location": self.location,
            "job_type": self.job_type,
            "employment_type": self.employment_type,
            "posted_at": self.posted_at,
        }


def load_jobs(output_dir: str = "output") -> List[JobRecord]:
    jobs = []
    parsed_dirs = set()
    for path in sorted(Path(output_dir).rglob("parsed.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        parsed_dirs.add(path.parent)
        jobs.append(_job_from_parsed(path, data))
    for path in sorted(Path(output_dir).rglob("content.html")):
        if path.parent in parsed_dirs:
            continue
        try:
            html = path.read_text(encoding="utf-8")
        except OSError:
            continue
        jobs.append(_job_from_content(path, html))
    return jobs


def filter_jobs(
    jobs: Iterable[JobRecord],
    *,
    company: str = "",
    category: str = "",
    employment_type: str = "",
    query: str = "",
) -> List[JobRecord]:
    query = query.strip().lower()
    results = []
    for job in jobs:
        if company and job.company_key != company:
            continue
        if category and job.category != category:
            continue
        if employment_type and job.employment_type != employment_type:
            continue
        if query and query not in _job_text(job).lower():
            continue
        results.append(job)
    return results


def paginate(items: List[Any], *, page: int, page_size: int) -> Dict[str, Any]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    total = len(items)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "items": items[start:end],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size if total else 0,
    }


def local_shortlist(
    resume_analysis: Dict[str, Any],
    jobs: Iterable[JobRecord],
    *,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    resume_text = _flatten(resume_analysis)
    resume_tokens = Counter(_tokens(resume_text.lower()))
    resume_terms = _adaptive_resume_terms(resume_text)
    candidate_years = _candidate_experience_years(resume_text)
    all_jobs = list(jobs)
    newest_posted_at = _newest_posted_at(all_jobs)
    shortlist = []
    for job in all_jobs:
        text = _job_text(job).lower()
        positive = sum(2 for term in resume_terms if term.lower() in text)
        experience_penalty, experience_fit = _experience_penalty(job, candidate_years)
        token_score = 0.0
        for token, count in resume_tokens.items():
            if len(token) >= 2 and token in text:
                token_score += min(count, 3) * 0.2
        base_score = positive + token_score - experience_penalty
        recency_boost = _recency_boost(job, newest_posted_at)
        score = base_score + recency_boost
        item = job.as_dict()
        item["local_base_score"] = round(base_score, 2)
        item["recency_boost"] = recency_boost
        item["local_score"] = round(score, 2)
        item["experience_penalty"] = experience_penalty
        item["experience_fit"] = experience_fit
        item["candidate_experience_years"] = candidate_years
        shortlist.append(item)
    shortlist.sort(key=lambda item: item["local_score"], reverse=True)
    return shortlist[:limit]


def match_resume_to_jobs(
    resume_analysis: Dict[str, Any],
    jobs: Iterable[JobRecord],
    *,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    shortlist_limit: int = DEFAULT_MATCH_SHORTLIST_LIMIT,
    http_client: Optional[HttpClient] = None,
) -> Dict[str, Any]:
    from .deepseek import DeepSeekClient

    all_jobs = list(jobs)
    shortlist = local_shortlist(resume_analysis, all_jobs, limit=shortlist_limit)
    client = DeepSeekClient(model=model, http_client=http_client)
    if not client.api_key:
        raise DeepSeekError("DEEPSEEK_API_KEY is not set")

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "你是资深互联网招聘官，熟悉产品、算法、研发、数据、运营等岗位。请只输出合法 json。",
            },
            {"role": "user", "content": _match_prompt(resume_analysis, shortlist)},
        ],
        "response_format": {"type": "json_object"},
        "stream": False,
        "max_tokens": MATCH_MAX_TOKENS,
    }
    try:
        response = (http_client or client.http_client).post_json(
            DEEPSEEK_CHAT_URL,
            payload,
            headers={"Authorization": f"Bearer {client.api_key}"},
        )
    except HttpError as exc:
        raise DeepSeekError(str(exc)) from exc

    try:
        deepseek_match = json.loads(_message_content(response))
    except json.JSONDecodeError as exc:
        raise DeepSeekError(f"DeepSeek returned invalid match JSON: {exc}") from exc
    if not isinstance(deepseek_match, dict):
        raise DeepSeekError("DeepSeek returned match JSON that is not an object")
    deepseek_match["best_matches"] = _normalized_best_matches(
        deepseek_match.get("best_matches", []),
        all_jobs,
    )
    return {
        "jd_count": len(all_jobs),
        "shortlist_count": len(shortlist),
        "model": model,
        "matched_at": datetime.now(timezone.utc).isoformat(),
        "local_shortlist": shortlist,
        "deepseek_match": deepseek_match,
    }


def _job_from_parsed(path: Path, data: Dict[str, Any]) -> JobRecord:
    title = str(data.get("title") or path.parent.name)
    company = str(data.get("company") or path.parent.parent.name)
    company_key, company_label = normalize_company(company, path)
    responsibilities = _string_list(data.get("responsibilities"))
    requirements = _string_list(data.get("requirements"))
    skills = _string_list(data.get("skills"))
    return JobRecord(
        id=_path_id(path),
        path=str(path),
        title=title,
        company=company,
        company_key=company_key,
        company_label=company_label,
        category=categorize_job(data),
        summary=str(data.get("summary") or ""),
        responsibilities=responsibilities,
        requirements=requirements,
        skills=skills,
        experience=str(data.get("experience") or ""),
        education=str(data.get("education") or ""),
        location=str(data.get("location") or ""),
        job_type=str(data.get("job_type") or ""),
        employment_type=classify_employment_type(data),
        posted_at=str(data.get("posted_at") or data.get("publish_time") or data.get("published_at") or data.get("updated_at") or ""),
    )


def _job_from_content(path: Path, html: str) -> JobRecord:
    title = _html_title(html) or path.parent.name.rsplit("-", 1)[0] or path.parent.name
    company_key, company_label = normalize_company(path.parent.parent.name, path)
    data = {"title": title, "company": path.parent.parent.name, "summary": _plain_text(html)[:1000]}
    return JobRecord(
        id=_path_id(path),
        path=str(path),
        title=title,
        company=path.parent.parent.name,
        company_key=company_key,
        company_label=company_label,
        category=categorize_job(data),
        summary=data["summary"],
        responsibilities=[],
        requirements=[],
        skills=[],
        experience="",
        education="",
        location="",
        job_type="",
        employment_type=classify_employment_type(data),
        posted_at="",
    )


def normalize_company(company: str, path: Optional[Path] = None) -> tuple:
    value = (company or "").strip()
    folder = path.parent.parent.name if path is not None and path.parent.parent else ""
    lowered = " ".join([value, folder]).lower()
    if any(term in lowered for term in ["bytedance", "byte dance", "字节", "抖音", "tiktok"]):
        return "bytedance", "字节跳动"
    if any(term in lowered for term in ["tencent", "腾讯", "csig"]):
        return "tencent", "腾讯"
    if any(term in lowered for term in ["alibaba", "阿里", "aliyun"]):
        return "alibaba", "阿里巴巴"
    key = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", value.lower()).strip("-") or "unknown"
    return key, value or "未知公司"


class _TitleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.current = ""
        self.h1_parts: List[str] = []
        self.title_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        if tag.lower() in {"h1", "title"}:
            self.current = tag.lower()

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == self.current:
            self.current = ""

    def handle_data(self, data: str) -> None:
        if self.current == "h1":
            self.h1_parts.append(data)
        elif self.current == "title":
            self.title_parts.append(data)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text:
            self.parts.append(text)


def _html_title(html: str) -> str:
    parser = _TitleParser()
    parser.feed(html)
    return " ".join(parser.h1_parts or parser.title_parts).strip()


def _plain_text(html: str) -> str:
    parser = _TextParser()
    parser.feed(html)
    return "\n".join(parser.parts)


def categorize_job(data: Dict[str, Any]) -> str:
    title = str(data.get("title") or "").lower()
    text = _flatten(
        [
            title,
            data.get("summary", ""),
            data.get("responsibilities", []),
            data.get("requirements", []),
            data.get("skills", []),
        ]
    ).lower()
    if any(term in title for term in ["安全", "风控", "防护"]):
        return "安全"
    if any(term in title for term in ["硬件", "嵌入式", "电气", "结构设计", "机械", "agv"]):
        return "硬件"
    if any(term in title for term in ["测试", "质量", "qa"]):
        return "测试"
    if any(term in title for term in ["交互设计", "视觉设计", "用户体验设计"]):
        return "设计"
    if "数据产品" in title:
        return "数据/商业分析"
    if any(term in title for term in ["产品经理", "产品策划", "产品负责人", "解决方案", "产品体验"]):
        return "产品"
    if any(term in title for term in ["ai", "大模型", "agent", "智能体", "llm", "豆包", "火山方舟"]):
        return "AI/大模型"
    if any(term in title for term in ["数据", "分析", "商业分析", "sql", "bi"]):
        return "数据/商业分析"
    if any(term in title for term in ["运营", "策略", "增长", "营销", "商务", "商品"]):
        return "运营/策略"
    if any(term in title for term in ["算法", "机器学习", "推荐", "自然语言", "计算机视觉", "多模态", "编解码"]):
        return "算法"
    if any(term in title for term in ["开发", "研发", "工程师", "客户端", "后端", "前端"]):
        return "研发"
    rules = [
        ("AI/大模型", ["ai", "大模型", "agent", "智能体", "llm", "豆包", "火山方舟"]),
        ("设计", ["设计", "交互", "视觉", "用户体验"]),
        ("算法", ["算法", "机器学习", "推荐", "自然语言", "计算机视觉", "多模态", "编解码"]),
        ("数据/商业分析", ["数据", "分析", "商业分析", "sql", "bi"]),
        ("运营/策略", ["运营", "策略", "增长", "营销", "商务", "商品"]),
        ("研发", ["研发", "开发", "工程师", "客户端", "后端", "前端", "java", "c++", "go"]),
    ]
    for category, terms in rules:
        if any(term in text for term in terms):
            return category
    return "其他"


def classify_employment_type(data: Dict[str, Any]) -> str:
    text = _flatten(
        [
            data.get("title", ""),
            data.get("job_type", ""),
            data.get("experience", ""),
            data.get("summary", ""),
            data.get("requirements", []),
        ]
    ).lower()
    internship_terms = ["实习", "intern", "internship"]
    if any(term in text for term in internship_terms):
        return "实习"
    return "正式"


def _path_id(path: Path) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", str(path.with_suffix(""))).strip("_")


def _string_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if value:
        return [str(value)]
    return []


def _job_text(job: JobRecord) -> str:
    return "\n".join(
        [
            job.title,
            job.company,
            job.category,
            job.summary,
            "\n".join(job.responsibilities),
            "\n".join(job.requirements),
            "\n".join(job.skills),
            job.experience,
            job.education,
            job.location,
            job.job_type,
            job.employment_type,
        ]
    )


def _normalized_best_matches(matches: Any, jobs: List[JobRecord]) -> List[Dict[str, Any]]:
    if not isinstance(matches, list):
        return []
    by_path = {job.path: job for job in jobs}
    by_title_company = {
        (_compact(job.title), _compact(job.company_label or job.company)): job for job in jobs
    }
    normalized = []
    for index, match in enumerate(matches, start=1):
        if not isinstance(match, dict):
            continue
        item = dict(match)
        job = by_path.get(str(item.get("jd_path") or ""))
        if job is None:
            job = by_title_company.get(
                (_compact(item.get("title")), _compact(item.get("company")))
            )
        if job is not None:
            item["job_id"] = job.id
            item["company"] = job.company_label or job.company
            item["title"] = job.title
            item["jd_path"] = job.path
            item["posted_at"] = job.posted_at
            recency_boost = _recency_boost(job, _newest_posted_at(jobs))
            if recency_boost > 0:
                base_score = _score_value(item.get("score"))
                if base_score > 0:
                    item["base_score"] = item.get("score")
                    item["recency_boost"] = recency_boost
                    item["score"] = round(min(100.0, base_score + recency_boost), 1)
        item["_score_value"] = _score_value(item.get("score"))
        item["_original_order"] = index
        normalized.append(item)
    normalized.sort(key=lambda item: (-item["_score_value"], item["_original_order"]))
    for rank, item in enumerate(normalized, start=1):
        item["rank"] = rank
        item.pop("_score_value", None)
        item.pop("_original_order", None)
    return normalized


def _newest_posted_at(jobs: Iterable[JobRecord]) -> Optional[datetime]:
    dates = [parsed for job in jobs if (parsed := iso_to_datetime(job.posted_at)) is not None]
    return max(dates) if dates else None


def _recency_boost(job: JobRecord, newest_posted_at: Optional[datetime]) -> float:
    posted_at = iso_to_datetime(job.posted_at)
    if posted_at is None or newest_posted_at is None:
        return 0.0
    age_days = max((newest_posted_at - posted_at).total_seconds() / 86400, 0)
    if age_days <= 3:
        return 2.0
    if age_days <= 14:
        return 1.5
    if age_days <= 30:
        return 1.0
    if age_days <= 90:
        return 0.5
    return 0.0


def _score_value(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return float(match.group(0)) if match else 0.0


def _compact(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").lower())


def _flatten(value: Any) -> str:
    if isinstance(value, dict):
        return "\n".join(_flatten(item) for item in value.values())
    if isinstance(value, list):
        return "\n".join(_flatten(item) for item in value)
    return str(value or "")


def _tokens(value: str) -> List[str]:
    return re.findall(r"[a-z0-9+#.]+|[\u4e00-\u9fff]{2,}", value)


def _adaptive_resume_terms(resume_text: str) -> List[str]:
    lowered = resume_text.lower()
    return [term for term in _domain_terms() if term.lower() in lowered]


def _domain_terms() -> List[str]:
    return [
        "产品",
        "产品经理",
        "电商",
        "数据",
        "数据分析",
        "SQL",
        "用户",
        "用户研究",
        "B端",
        "平台",
        "物流",
        "履约",
        "商家",
        "策略",
        "运营",
        "增长",
        "AI",
        "机器人",
        "大模型",
        "商业",
        "需求",
        "调研",
        "转化",
        "协同",
        "项目管理",
        "统计",
        "文本分析",
        "内容",
        "服务零售",
        "算法",
        "算法工程师",
        "机器学习",
        "深度学习",
        "推荐",
        "搜索",
        "自然语言处理",
        "nlp",
        "计算机视觉",
        "cv",
        "多模态",
        "大模型",
        "llm",
        "强化学习",
        "模型训练",
        "模型推理",
        "python",
        "pytorch",
        "tensorflow",
        "研发",
        "后端",
        "前端",
        "客户端",
        "java",
        "go",
        "c++",
        "测试",
        "安全",
        "硬件",
        "嵌入式",
    ]


def _experience_penalty(job: JobRecord, candidate_years: int) -> tuple:
    text = _job_text(job)
    lowered = text.lower()
    if job.employment_type == "实习":
        return 0, "实习岗位，经验门槛较低"
    has_senior_signal = any(term in lowered for term in _senior_terms())
    max_years = _max_required_years(text)
    required_years = max(max_years, 5 if has_senior_signal else 0)
    if required_years and candidate_years >= required_years:
        return 0, f"候选人约 {candidate_years} 年经验，满足 JD 的 {required_years} 年经验门槛"
    if has_senior_signal and candidate_years < required_years:
        return 10, f"包含专家/资深/负责人等高经验信号，候选人约 {candidate_years} 年经验，低于预估门槛"
    if max_years >= 5:
        return 10, f"JD 要求 {max_years} 年及以上经验，候选人约 {candidate_years} 年经验，差距较大"
    if max_years >= 3:
        return 8, f"JD 要求 {max_years} 年及以上经验，候选人约 {candidate_years} 年经验，经验匹配度较低"
    if max_years >= 2 and candidate_years < max_years:
        return 4, f"JD 要求 {max_years} 年经验，候选人约 {candidate_years} 年经验，有一定门槛"
    return 0, "未发现明显高年限经验门槛"


def _senior_terms() -> List[str]:
    return [
        "专家",
        "高级",
        "资深",
        "负责人",
        "leader",
        "lead",
        "senior",
        "principal",
        "staff",
    ]


def _max_required_years(text: str) -> int:
    years = []
    patterns = [
        r"(\d+)\s*(?:年|\+)\s*(?:以上|及以上|工作经验|经验)",
        r"(\d+)\s*-\s*(\d+)\s*年",
        r"(\d+)\s*年以上",
        r"(\d+)\s*years?\s*(?:of)?\s*experience",
        r"over\s*(\d+)\s*years?",
        r"(\d+)\s*\+\s*years?",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            values = [int(value) for value in match.groups() if value and value.isdigit()]
            if values:
                years.append(max(values))
    return max(years) if years else 0


def _candidate_experience_years(resume_text: str) -> int:
    years = _max_required_years(resume_text)
    if years:
        return years
    lowered = resume_text.lower()
    if any(term in lowered for term in ["在校", "应届", "秋招", "实习", "学生", "本科", "硕士", "博士"]):
        return 0
    return 0


def _compact_resume_analysis(resume_analysis: Dict[str, Any]) -> Dict[str, Any]:
    keys = [
        "candidate_profile",
        "target_roles",
        "skills",
        "core_strengths",
        "strongest_experiences",
        "projects",
        "work_experience",
        "education",
        "resume_risks_or_gaps",
    ]
    compact = {key: resume_analysis[key] for key in keys if key in resume_analysis}
    return compact or resume_analysis


def _compact_shortlist(shortlist: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    compact = []
    for item in shortlist:
        compact.append(
            {
                "id": item.get("id", ""),
                "path": item.get("path", ""),
                "title": item.get("title", ""),
                "company": item.get("company_label") or item.get("company", ""),
                "category": item.get("category", ""),
                "summary": item.get("summary", ""),
                "requirements": _truncate_list(item.get("requirements"), 4, 120),
                "skills": _truncate_list(item.get("skills"), 8, 40),
                "experience": item.get("experience", ""),
                "education": item.get("education", ""),
                "employment_type": item.get("employment_type", ""),
                "posted_at": item.get("posted_at", ""),
                "local_score": item.get("local_score", 0),
                "experience_fit": item.get("experience_fit", ""),
            }
        )
    return compact


def _truncate_list(value: Any, limit: int, item_limit: int) -> List[str]:
    return [str(item)[:item_limit] for item in _string_list(value)[:limit]]


def _match_prompt(resume_analysis: Dict[str, Any], shortlist: List[Dict[str, Any]]) -> str:
    schema = {
        "best_matches": [
            {
                "rank": 1,
                "score": 92,
                "company": "",
                "title": "",
                "jd_path": "",
                "match_level": "强匹配/中匹配/弱匹配",
                "why_match": [],
                "resume_evidence": [],
                "risks": [],
                "application_angle": "",
            }
        ],
        "overall_recommendation": "",
    }
    compact_resume = _compact_resume_analysis(resume_analysis)
    compact_shortlist = _compact_shortlist(shortlist)
    return f"""请基于候选人的简历解析结果和 JD 初筛列表，快速找出最匹配的 JD。

要求：
1. 只从给定 shortlist 中选择；
2. 输出严格合法 JSON，不要 markdown；
3. 用 0-100 分评分；
4. 最多返回前 5 个；
5. 解释保持简短，每个列表最多 3 条；
6. 必须先根据简历解析结果识别候选人的真实目标方向和能力背景，不要默认候选人想做产品经理；
7. 如果候选人是算法/研发/数据等技术方向，算法研发岗、工程研发岗、数据岗应按技术能力匹配度正常评分，不得因为“不是产品经理经历”而降分；
8. 只有当 JD 与候选人的目标方向和核心能力明显不一致时才降分，例如算法候选人匹配纯运营岗、产品候选人匹配纯算法岗；
9. 经验要求是重要评分项：必须先根据简历解析结果判断候选人的工作经验阶段和大致年限，再与 JD 的经验要求进行匹配；
10. 如果候选人经验年限低于 JD 要求，或 JD 包含专家/资深/高级/负责人/Leader/Senior 等高经验信号，必须显著降分，并在 risks 中说明经验差距；
11. 如果候选人经验年限满足或超过 JD 要求，不要因为 JD 写了 3 年以上、5 年以上或高级/资深而机械降分，应继续看技能、方向和项目证据；
12. 对经验明显不足的候选人：专家/资深/负责人岗位通常不应超过 45 分，3 年及以上经验岗位通常不应超过 55 分；
13. 优先推荐与候选人目标方向、核心能力和经验阶段同时匹配的 JD；
14. 在匹配度接近时，应给发布时间更新的岗位小幅加权，但时间因素不能压过方向、技能和经验匹配度。

输出 schema：
{json.dumps(schema, ensure_ascii=False, indent=2)}

候选人简历解析：
{json.dumps(compact_resume, ensure_ascii=False)[:MATCH_RESUME_CHAR_LIMIT]}

JD shortlist：
{json.dumps(compact_shortlist, ensure_ascii=False)[:MATCH_SHORTLIST_CHAR_LIMIT]}
"""
