import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Union

from .deepseek import DEFAULT_DEEPSEEK_MODEL, DeepSeekClient
from .utils import write_text


PARSED_FILENAME = "parsed.json"


@dataclass(frozen=True)
class ParseResult:
    input_path: Path
    output_path: Path
    ok: bool
    skipped: bool = False
    error: Optional[str] = None


def parse_output(
    output_dir: str = "output",
    *,
    company: Optional[str] = None,
    overwrite: bool = False,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    client: Optional[DeepSeekClient] = None,
) -> List[ParseResult]:
    root = Path(output_dir)
    search_root = root / company if company else root
    return [
        parse_job_path(path, overwrite=overwrite, model=model, client=client)
        for path in _content_paths(search_root)
    ]


def parse_job_path(
    path: Union[str, Path],
    *,
    overwrite: bool = False,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    client: Optional[DeepSeekClient] = None,
) -> ParseResult:
    input_path = Path(path)
    if input_path.is_dir():
        input_path = input_path / "content.html"
    output_path = input_path.parent / PARSED_FILENAME

    if output_path.exists() and not overwrite:
        return ParseResult(input_path, output_path, ok=True, skipped=True)
    if not input_path.exists():
        return ParseResult(input_path, output_path, ok=False, error="content.html not found")

    parse_client = client or DeepSeekClient(model=model)
    try:
        html = input_path.read_text(encoding="utf-8")
        parsed = parse_client.parse_jd(
            html,
            company=_company_from_path(input_path),
            job_id=_job_id_from_path(input_path),
            source_path=input_path.name,
        )
        parsed = _normalize_parsed(
            parsed,
            input_path=input_path,
            model=getattr(parse_client, "model", model),
        )
        write_text(output_path, json.dumps(parsed, ensure_ascii=False, indent=2) + "\n")
        return ParseResult(input_path, output_path, ok=True)
    except Exception as exc:
        return ParseResult(input_path, output_path, ok=False, error=str(exc))


def _content_paths(root: Path) -> Iterable[Path]:
    if not root.exists():
        return []
    return sorted(path for path in root.rglob("content.html") if path.is_file())


def _normalize_parsed(parsed: dict, *, input_path: Path, model: str) -> dict:
    parsed_at = datetime.now(timezone.utc).isoformat()
    normalized = {
        "title": "",
        "company": _company_from_path(input_path),
        "job_id": _job_id_from_path(input_path),
        "summary": "",
        "responsibilities": [],
        "requirements": [],
        "skills": [],
        "experience": "",
        "education": "",
        "location": "",
        "job_type": "",
        "language": "",
        "source_html": input_path.name,
        "model": model,
        "parsed_at": parsed_at,
    }
    for key, value in parsed.items():
        if key in normalized:
            normalized[key] = value
    normalized["source_html"] = input_path.name
    normalized["model"] = model
    normalized["parsed_at"] = parsed_at
    return normalized


def _company_from_path(input_path: Path) -> str:
    try:
        return input_path.parent.parent.name
    except IndexError:
        return ""


def _job_id_from_path(input_path: Path) -> str:
    folder_name = input_path.parent.name
    if "-" not in folder_name:
        return folder_name
    return folder_name.rsplit("-", 1)[-1]
