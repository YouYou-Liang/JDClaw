import asyncio
import json
from types import SimpleNamespace

from jdclaw.agent import MCPAgent, SYSTEM_PROMPT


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


def test_agent_prompt_requires_mcp_for_real_jds():
    assert "必须优先调用 MCP 工具" in SYSTEM_PROMPT
    assert "list_jobs" in SYSTEM_PROMPT
    assert "get_job" in SYSTEM_PROMPT
    assert "不要声称“无法主动访问招聘网站或实时搜索”" in SYSTEM_PROMPT


def test_agent_runs_one_tool_call_round():
    agent = MCPAgent(client=FakeDeepSeekClient())

    answer = asyncio.run(agent.answer(FakeSession(), [], "找算法岗位"))

    assert answer == "找到 1 个算法岗位。"


def test_agent_announces_mcp_service_before_tool_call(capsys):
    agent = MCPAgent(client=FakeDeepSeekClient())

    asyncio.run(agent.answer(FakeSession(), [], "找算法岗位"))

    captured = capsys.readouterr()
    assert "Agent> 调用 MCP 服务：JDClaw MCP，工具：list_jobs" in captured.out


class ToolLimitClient:
    api_key = "test-key"

    def __init__(self):
        self.calls = 0
        self.final_tools = None

    def chat_message(self, messages, *, tools, max_tokens):
        self.calls += 1
        if tools:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call-{self.calls}",
                        "type": "function",
                        "function": {
                            "name": "list_jobs",
                            "arguments": json.dumps({"query": "产品经理"}, ensure_ascii=False),
                        },
                    }
                ],
            }
        self.final_tools = tools
        assert "停止继续调用工具" in messages[-1]["content"]
        return {"role": "assistant", "content": "基于已有工具结果，找到 5 个产品经理岗位。"}


class RepeatToolSession:
    async def call_tool(self, name, arguments):
        return SimpleNamespace(structuredContent={"items": [{"title": "产品经理"}], "total": 5})


def test_agent_summarizes_existing_results_after_tool_round_limit():
    client = ToolLimitClient()
    agent = MCPAgent(client=client)

    answer = asyncio.run(agent.answer(RepeatToolSession(), [{"type": "function", "function": {"name": "list_jobs"}}], "获取字节最近5个产品经理JD"))

    assert answer == "基于已有工具结果，找到 5 个产品经理岗位。"
    assert client.final_tools == []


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


def test_agent_trim_history_preserves_pinned_context_messages():
    agent = MCPAgent(client=LongAnswerClient(), pinned_message_count=3)
    agent.messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "本次会话记忆：已上传简历"},
        {"role": "assistant", "content": "我会基于已上传材料。"},
    ] + [
        {"role": "user" if index % 2 else "assistant", "content": f"history-{index}"}
        for index in range(20)
    ]

    agent._trim_history()

    assert agent.messages[0]["content"] == "system"
    assert agent.messages[1]["content"] == "本次会话记忆：已上传简历"
    assert agent.messages[2]["content"] == "我会基于已上传材料。"
    assert len(agent.messages) == 14
