import json
from http.cookiejar import CookieJar
from typing import Any, Dict, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener


class HttpError(RuntimeError):
    pass


class HttpClient:
    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout
        self.cookie_jar = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookie_jar))
        self.default_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0 Safari/537.36"
            ),
            "Accept": "application/json,text/html,*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

    def get_text(
        self,
        url: str,
        headers: Optional[Mapping[str, str]] = None,
        params: Optional[Mapping[str, Any]] = None,
    ) -> str:
        if params:
            sep = "&" if "?" in url else "?"
            url = url + sep + urlencode({k: v for k, v in params.items() if v is not None})
        return self._request("GET", url, headers=headers)

    def post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        headers: Optional[Mapping[str, str]] = None,
        params: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        if params:
            sep = "&" if "?" in url else "?"
            url = url + sep + urlencode({k: v for k, v in params.items() if v is not None})
        text = self._request(
            "POST",
            url,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise HttpError(f"Invalid JSON response from {url}: {exc}") from exc

    def get_json(
        self,
        url: str,
        headers: Optional[Mapping[str, str]] = None,
        params: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        text = self.get_text(url, headers=headers, params=params)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise HttpError(f"Invalid JSON response from {url}: {exc}") from exc

    def _request(
        self,
        method: str,
        url: str,
        body: Optional[bytes] = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> str:
        merged_headers = {**self.default_headers, **(headers or {})}
        request = Request(url, data=body, headers=merged_headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read().decode(charset, errors="replace")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise HttpError(f"{method} {url} failed with HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise HttpError(f"{method} {url} failed: {exc.reason}") from exc

    def cookie_value(self, name: str) -> Optional[str]:
        for cookie in self.cookie_jar:
            if cookie.name == name:
                return cookie.value
        return None
