import json

import pytest

from jdclaw.deepseek import DEEPSEEK_CHAT_URL, DeepSeekClient, DeepSeekError


class FakeHttpClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post_json(self, url, payload, headers=None, params=None):
        self.calls.append((url, payload, headers, params))
        return self.response


def test_deepseek_client_requests_json_output():
    response = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "title": "算法工程师",
                            "responsibilities": ["build models"],
                        }
                    )
                }
            }
        ]
    }
    http_client = FakeHttpClient(response)
    client = DeepSeekClient(api_key="test-key", model="deepseek-v4-flash", http_client=http_client)

    parsed = client.parse_jd("<h1>算法工程师</h1>", company="alibaba", job_id="123")

    assert parsed["title"] == "算法工程师"
    url, payload, headers, params = http_client.calls[0]
    assert url == DEEPSEEK_CHAT_URL
    assert payload["model"] == "deepseek-v4-flash"
    assert payload["response_format"] == {"type": "json_object"}
    assert "json" in payload["messages"][0]["content"].lower()
    assert headers["Authorization"] == "Bearer test-key"
    assert params is None


def test_deepseek_client_requires_api_key(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    client = DeepSeekClient(api_key="", http_client=FakeHttpClient({}))

    with pytest.raises(DeepSeekError, match="DEEPSEEK_API_KEY"):
        client.parse_jd("<h1>岗位</h1>")


def test_deepseek_client_rejects_invalid_json():
    response = {"choices": [{"message": {"content": "not json"}}]}
    client = DeepSeekClient(api_key="test-key", http_client=FakeHttpClient(response))

    with pytest.raises(DeepSeekError, match="invalid JSON"):
        client.parse_jd("<h1>岗位</h1>")
