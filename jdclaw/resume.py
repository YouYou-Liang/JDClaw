import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from xml.etree import ElementTree
from zipfile import ZipFile

from .deepseek import DEEPSEEK_CHAT_URL, DEFAULT_DEEPSEEK_MODEL, DeepSeekError, _message_content
from .http import HttpClient, HttpError
from .utils import write_text


RESUME_ANALYSIS_FILENAME = "resume_analysis.json"


def extract_resume_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf_text(path)
    if suffix == ".docx":
        return _extract_docx_text(path)
    raise RuntimeError("only PDF or Word (.docx) resumes are supported")


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf is required to extract PDF resumes") from exc

    reader = PdfReader(str(path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if not text:
        raise RuntimeError("PDF text extraction returned empty content")
    return text


def _extract_docx_text(path: Path) -> str:
    try:
        with ZipFile(path) as archive:
            document_xml = archive.read("word/document.xml")
    except KeyError as exc:
        raise RuntimeError("Word resume is missing word/document.xml") from exc

    root = ElementTree.fromstring(document_xml)
    namespaces = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for paragraph in root.findall(".//w:p", namespaces):
        texts = [node.text or "" for node in paragraph.findall(".//w:t", namespaces)]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    text = "\n".join(paragraphs).strip()
    if not text:
        raise RuntimeError("Word text extraction returned empty content")
    return text


def analyze_resume_text(
    text: str,
    *,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    http_client: Optional[HttpClient] = None,
) -> Dict[str, Any]:
    from .deepseek import DeepSeekClient

    client = DeepSeekClient(model=model, http_client=http_client)
    if not client.api_key:
        raise DeepSeekError("DEEPSEEK_API_KEY is not set")

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "你是资深互联网招聘官和简历顾问，熟悉产品、算法、研发、数据、运营等岗位。请只输出合法 json。",
            },
            {"role": "user", "content": _resume_prompt(text)},
        ],
        "response_format": {"type": "json_object"},
        "stream": False,
        "max_tokens": 8192,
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
        analysis = json.loads(_message_content(response))
    except json.JSONDecodeError as exc:
        raise DeepSeekError(f"DeepSeek returned invalid resume JSON: {exc}") from exc
    if not isinstance(analysis, dict):
        raise DeepSeekError("DeepSeek returned resume JSON that is not an object")
    return analysis


def analyze_resume_file(
    path: Path,
    *,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    http_client: Optional[HttpClient] = None,
) -> Dict[str, Any]:
    text = extract_resume_text(path)
    analysis = analyze_resume_text(text, model=model, http_client=http_client)
    return {
        "source_resume": path.name,
        "model": model,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "analysis": analysis,
    }


def save_resume_analysis(path: Path, data: Dict[str, Any]) -> Path:
    output_path = path / RESUME_ANALYSIS_FILENAME
    write_text(output_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return output_path


def _resume_prompt(text: str) -> str:
    schema = {
        "candidate_profile": {
            "name": "",
            "target_roles": [],
            "education_summary": "",
            "experience_summary": "",
        },
        "core_strengths": [],
        "role_competencies": {
            "technical_skills": "",
            "domain_knowledge": "",
            "data_analysis": "",
            "product_or_business_sense": "",
            "collaboration": "",
        },
        "experience_breakdown": [],
        "project_highlights": [],
        "skills": [],
        "resume_risks_or_gaps": [],
        "optimization_suggestions": [],
        "interview_talking_points": [],
        "overall_assessment": "",
    }
    return f"""请分析下面这份中文简历，输出严格合法 JSON，不要 markdown。

请按如下 schema 输出，并尽量保留可量化成果：
{json.dumps(schema, ensure_ascii=False, indent=2)}

分析重点：
1. 候选人真实适合的互联网岗位方向，不要默认其目标是产品经理；
2. 简历中最强的经历与证据；
3. 与目标方向相关的核心能力，例如算法/研发/数据/产品/运营能力、业务理解、协作能力；
4. 简历风险、表达问题、优化建议；
5. 可用于面试的 STAR 话术要点。

简历文本：
{text[:24000]}
"""
