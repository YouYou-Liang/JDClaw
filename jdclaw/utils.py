import re
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional


CHINA_TZ = timezone(timedelta(hours=8))


def safe_slug(value: str, fallback: str = "job", max_len: int = 80) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-._")
    if not value:
        value = fallback
    return value[:max_len].strip("-._") or fallback


def unique_jobs(jobs: Iterable[Any]) -> Iterator[Any]:
    seen = set()
    for job in jobs:
        key = (getattr(job, "company", ""), getattr(job, "job_id", ""), getattr(job, "url", ""))
        if key in seen:
            continue
        seen.add(key)
        yield job


def first_present(data: Mapping[str, Any], names: Iterable[str], default: str = "") -> str:
    for name in names:
        value = data.get(name)
        if value is not None and value != "":
            return str(value)
    return default


def html_document(title: str, sections: Mapping[str, Optional[str]]) -> str:
    parts = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{escape(title)}</title>",
        "</head>",
        "<body>",
        f"<h1>{escape(title)}</h1>",
    ]
    for heading, content in sections.items():
        if content is None or str(content).strip() == "":
            continue
        parts.append(f"<h2>{escape(heading)}</h2>")
        parts.append(f"<div>{normalize_html_fragment(str(content))}</div>")
    parts.extend(["</body>", "</html>"])
    return "\n".join(parts)


def normalize_html_fragment(value: str) -> str:
    if "<" in value and ">" in value:
        return value
    return "<br>\n".join(escape(line) for line in value.splitlines())


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def parse_since_date(value: str) -> datetime:
    parsed = date.fromisoformat(value)
    return datetime.combine(parsed, time.min, tzinfo=CHINA_TZ).astimezone(timezone.utc)


def date_text_to_iso(value: str) -> Optional[str]:
    match = re.search(
        r"(?P<year>20\d{2})\s*(?:-|/|年)\s*(?P<month>\d{1,2})\s*(?:-|/|月)\s*(?P<day>\d{1,2})",
        value,
    )
    if not match:
        return None
    try:
        parsed = datetime(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
            tzinfo=CHINA_TZ,
        )
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def timestamp_to_iso(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return None
    if timestamp > 10_000_000_000:
        timestamp = timestamp / 1000
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def iso_to_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
