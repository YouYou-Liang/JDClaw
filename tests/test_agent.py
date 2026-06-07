import asyncio
import json
from types import SimpleNamespace

from jdclaw.agent import MCPAgent


class FakeDeepSeekClient:
    api_key = "test-key"

    def __init__(self):
        self.calls = 0

    def chat_message(self, messages, *, tools, max_tokens):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "list_jobs",
                            "arguments": json.dumps({"query": "算法"}, ensure_ascii=False),
                        },
                    }
                ],
            }
        assert messages[-1]["role"] == "tool"
        assert "推荐算法" in messages[-1]["content"]
        return {"role": "assistant", "content": "找到 1 个算法岗位。"}


class FakeSession:
    async def call_tool(self, name, arguments):
        assert name == "list_jobs"
        assert arguments == {"query": "算法"}
        return SimpleNamespace(structuredContent={"items": [{"title": "推荐算法"}], "total": 1})


def test_agent_runs_one_tool_call_round():
    agent = MCPAgent(client=FakeDeepSeekClient())

    answer = asyncio.run(agent.answer(FakeSession(), [], "找算法岗位"))

    assert answer == "找到 1 个算法岗位。"


def test_agent_announces_mcp_service_before_tool_call(capsys):
    agent = MCPAgent(client=FakeDeepSeekClient())

    asyncio.run(agent.answer(FakeSession(), [], "找算法岗位"))

    captured = capsys.readouterr()
    assert "Agent> 调用 MCP 服务：JDClaw MCP，工具：list_jobs" in captured.out


class LongAnswerClient:
    api_key = "test-key"

    def chat_message(self, messages, *, tools, max_tokens):
        return {"role": "assistant", "content": "简历" * 1000}


def test_agent_truncates_long_assistant_history():
    agent = MCPAgent(client=LongAnswerClient())

    answer = asyncio.run(agent.answer(FakeSession(), [], "输出完整简历"))

    assert len(answer) == 2000
    assert len(agent.messages[-1]["content"]) < len(answer)
    assert "已在对话历史中截断" in agent.messages[-1]["content"]
