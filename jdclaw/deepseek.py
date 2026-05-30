import json
import os
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from .http import HttpClient, HttpError


DEEPSEEK_CHAT_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"


class DeepSeekError(RuntimeError):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts = []

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text:
            self.parts.append(text)

    def get_text(self) -> str:
        return "\n".join(self.parts)


class DeepSeekClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = DEFAULT_DEEPSEEK_MODEL,
        http_client: Optional[HttpClient] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY")
        self.model = model
        self.http_client = http_client or HttpClient(timeout=120.0)

    def chat(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        max_tokens: int = 4096,
    ) -> Dict[str, Any]:
        if not self.api_key:
            raise DeepSeekError("DEEPSEEK_API_KEY is not set")

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        try:
            return self.http_client.post_json(
                DEEPSEEK_CHAT_URL,
                payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except HttpError as exc:
            raise DeepSeekError(str(exc)) from exc

    def chat_message(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        max_tokens: int = 4096,
    ) -> Dict[str, Any]:
        return _message(self.chat(messages, tools=tools, response_format=response_format, max_tokens=max_tokens))

    def parse_jd(
        self,
        html: str,
        *,
        company: str = "",
        job_id: str = "",
        source_path: str = "content.html",
    ) -> Dict[str, Any]:
        payload_messages = [
            {"role": "system", "content": _system_prompt()},
            {
                "role": "user",
                "content": _user_prompt(
                    _html_to_text(html),
                    company=company,
                    job_id=job_id,
                    source_path=source_path,
                ),
            },
        ]
        response = self.chat(
            payload_messages,
            response_format={"type": "json_object"},
            max_tokens=4096,
        )
        content = _message_content(response)
        if not content:
            raise DeepSeekError("DeepSeek returned empty content")
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise DeepSeekError(f"DeepSeek returned invalid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise DeepSeekError("DeepSeek returned JSON that is not an object")
        return parsed


def _html_to_text(html: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(html)
    text = extractor.get_text()
    return text or html


def _message(response: Dict[str, Any]) -> Dict[str, Any]:
    try:
        message = response["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise DeepSeekError("DeepSeek response is missing choices[0].message") from exc
    if not isinstance(message, dict):
        raise DeepSeekError("DeepSeek response message is not an object")
    return message


def _message_content(response: Dict[str, Any]) -> str:
    return str(_message(response).get("content") or "")


def _system_prompt() -> str:
    return (
        "你是招聘 JD 解析器。请只输出合法 json，不要输出 markdown。"
        "所有数组字段无法判断时输出空数组，字符串字段无法判断时输出空字符串。"
    )


def _user_prompt(text: str, *, company: str, job_id: str, source_path: str) -> str:
    return f"""请把下面的招聘 JD 解析成固定 json 对象。

EXAMPLE JSON OUTPUT:
{{
  "title": "算法工程师",
  "company": "{company}",
  "job_id": "{job_id}",
  "summary": "一句话概括岗位",
  "responsibilities": ["职责 1"],
  "requirements": ["要求 1"],
  "skills": ["Python"],
  "experience": "3 年以上",
  "education": "本科",
  "location": "北京",
  "job_type": "全职",
  "language": "zh-CN",
  "source_html": "{source_path}"
}}

JD TEXT:
{text[:20000]}
"""
