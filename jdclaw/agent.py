import argparse
import asyncio
import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional

from .deepseek import DEFAULT_DEEPSEEK_MODEL, DeepSeekClient


SYSTEM_PROMPT = """你是 JDClaw 招聘与简历助手。你可以通过工具抓取、解析、筛选 JD，分析简历，匹配岗位，并针对具体 JD 生成 Markdown 简历修改稿。

回答规则：
1. 用中文简洁回答；
2. 需要真实数据时优先调用工具，不要编造岗位或简历内容；
3. 用户要修改简历时，先确认有简历文本/文件和目标 JD；如果上下文里已经有匹配结果或 job_id，可以直接调用 tailor_resume_for_jd；
4. 工具返回错误时，说明原因和下一步可执行操作；
5. 针对简历的后续小修改，默认只输出被修改的段落和改动说明；只有用户明确说“完整版本”“完整简历”“全部输出”时，才重新输出整份简历。
"""


MAX_HISTORY_MESSAGES = 14
MAX_ASSISTANT_HISTORY_CHARS = 1200
MAX_TOOL_RESULT_CHARS = 16000
DEFAULT_MCP_SERVICE_NAME = "JDClaw MCP"


class MCPAgent:
    def __init__(
        self,
        *,
        output_dir: str = "output",
        upload_dir: str = "resume_uploads",
        model: str = DEFAULT_DEEPSEEK_MODEL,
        client: Optional[DeepSeekClient] = None,
        mcp_service_name: str = DEFAULT_MCP_SERVICE_NAME,
        mcp_call_notifier: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.output_dir = output_dir
        self.upload_dir = upload_dir
        self.model = model
        self.client = client or DeepSeekClient(model=model)
        self.mcp_service_name = mcp_service_name
        self.mcp_call_notifier = mcp_call_notifier or _print_mcp_call_notice
        self.messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]

    async def run_repl(self) -> None:
        if not self.client.api_key:
            raise RuntimeError("DEEPSEEK_API_KEY is not set")
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError as exc:
            raise RuntimeError("MCP support requires: pip install -e '.[agent]'") from exc

        server_params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "jdclaw",
                "mcp",
                "--output",
                self.output_dir,
                "--uploads",
                self.upload_dir,
                "--model",
                self.model,
            ],
            env=dict(os.environ),
        )
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = _deepseek_tools((await session.list_tools()).tools)
                print("JDClaw agent ready. Type exit or quit to stop.")
                prompt = _make_prompt_session()
                while True:
                    try:
                        user_input = (await _read_user_input(prompt)).strip()
                    except EOFError:
                        print()
                        break
                    if not user_input:
                        continue
                    if user_input.lower() in {"exit", "quit"}:
                        break
                    answer = await self.answer(session, tools, user_input)
                    print(f"Agent> {answer}")

    async def answer(self, session: Any, tools: List[Dict[str, Any]], user_input: str) -> str:
        self.messages.append({"role": "user", "content": user_input})
        self._trim_history()
        for _ in range(8):
            message = self.client.chat_message(
                self.messages,
                tools=tools,
                max_tokens=8192,
            )
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                content = str(message.get("content") or "")
                self.messages.append({"role": "assistant", "content": _assistant_history_content(content)})
                self._trim_history()
                return content

            self.messages.append(_assistant_tool_message(message))
            for call in tool_calls:
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                arguments = _parse_arguments(function.get("arguments"))
                tool_call_id = str(call.get("id") or name)
                self.mcp_call_notifier(self.mcp_service_name, name or "未知工具")
                try:
                    result = await session.call_tool(name, arguments=arguments)
                    content = _truncate(_tool_result_content(result), MAX_TOOL_RESULT_CHARS)
                except Exception as exc:
                    content = json.dumps({"error": str(exc)}, ensure_ascii=False)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call_id,
                        "name": name,
                        "content": content,
                    }
                )
        return "工具调用轮次过多，已停止。请把目标拆小后再试。"

    def _trim_history(self) -> None:
        if len(self.messages) <= MAX_HISTORY_MESSAGES:
            return
        system = self.messages[:1]
        recent = self.messages[-(MAX_HISTORY_MESSAGES - 1):]
        self.messages = system + recent


def _assistant_history_content(content: str) -> str:
    return _truncate(content, MAX_ASSISTANT_HISTORY_CHARS)


def _print_mcp_call_notice(service_name: str, tool_name: str) -> None:
    print(f"Agent> 调用 MCP 服务：{service_name}，工具：{tool_name}", flush=True)


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n[内容过长，已在对话历史中截断；如需完整版本请让用户重新明确要求。]"


def _make_prompt_session():
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.history import InMemoryHistory
    except ImportError:
        return None

    return PromptSession(history=InMemoryHistory())


async def _read_user_input(prompt_session: Any) -> str:
    if prompt_session is None:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: input("你> "))
    return await prompt_session.prompt_async("你> ")


def _deepseek_tools(mcp_tools: Any) -> List[Dict[str, Any]]:
    tools = []
    for tool in mcp_tools:
        schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
        if hasattr(schema, "model_dump"):
            schema = schema.model_dump(exclude_none=True)
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": getattr(tool, "description", None) or "",
                    "parameters": schema or {"type": "object", "properties": {}},
                },
            }
        )
    return tools


def _assistant_tool_message(message: Dict[str, Any]) -> Dict[str, Any]:
    kept = {"role": "assistant", "content": message.get("content") or ""}
    if message.get("tool_calls"):
        kept["tool_calls"] = message["tool_calls"]
    return kept


def _parse_arguments(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        data = json.loads(str(raw))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _tool_result_content(result: Any) -> str:
    structured = getattr(result, "structuredContent", None) or getattr(result, "structured_content", None)
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False)
    content_blocks = getattr(result, "content", []) or []
    texts = []
    for block in content_blocks:
        text = getattr(block, "text", None)
        if text is not None:
            texts.append(str(text))
    if texts:
        return "\n".join(texts)
    return json.dumps({"result": str(result)}, ensure_ascii=False)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jdclaw-agent")
    parser.add_argument("--output", default="output", help="output root directory")
    parser.add_argument("--uploads", default="resume_uploads", help="resume upload/report directory")
    parser.add_argument("--model", default=DEFAULT_DEEPSEEK_MODEL, help="DeepSeek model")
    args = parser.parse_args(argv)
    agent = MCPAgent(output_dir=args.output, upload_dir=args.uploads, model=args.model)
    asyncio.run(agent.run_repl())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
