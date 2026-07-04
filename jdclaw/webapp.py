import asyncio
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from .agent import DEFAULT_MCP_SERVICE_NAME, MCPAgent, _deepseek_tools
from .deepseek import DEFAULT_DEEPSEEK_MODEL
from .matcher import (
    CATEGORIES,
    EMPLOYMENT_TYPES,
    filter_jobs,
    load_jobs,
    match_resume_to_jobs,
    paginate,
)
from .resume import analyze_resume_file, extract_resume_text, save_resume_analysis
from .utils import safe_slug, write_text


def create_app(
    *,
    output_dir: str = "output",
    upload_dir: str = "resume_uploads",
    model: str = DEFAULT_DEEPSEEK_MODEL,
):
    try:
        from flask import Flask, jsonify, render_template_string, request
        from werkzeug.utils import secure_filename
    except ImportError as exc:
        raise RuntimeError("Flask is required for the web UI. Install with: pip install -e '.[web]'") from exc

    app = Flask(__name__)
    app.config["JDCLAW_OUTPUT_DIR"] = output_dir
    app.config["JDCLAW_UPLOAD_DIR"] = upload_dir
    app.config["JDCLAW_MODEL"] = model

    @app.get("/")
    def index():
        return render_template_string(INDEX_HTML)

    @app.get("/agent")
    def agent_page():
        return render_template_string(AGENT_HTML)

    @app.get("/jobs/<job_id>")
    def job_page(job_id: str):
        return render_template_string(DETAIL_HTML, job_id=job_id)

    @app.get("/api/meta")
    def meta():
        jobs = load_jobs(app.config["JDCLAW_OUTPUT_DIR"])
        companies = sorted(
            {job.company_key: job.company_label for job in jobs if job.company_key}.items(),
            key=lambda item: item[1],
        )
        return jsonify(
            {
                "total_jobs": len(jobs),
                "companies": [{"key": key, "label": label} for key, label in companies],
                "categories": CATEGORIES,
                "employment_types": EMPLOYMENT_TYPES,
                "model": app.config["JDCLAW_MODEL"],
            }
        )

    @app.get("/api/jobs")
    def jobs():
        all_jobs = load_jobs(app.config["JDCLAW_OUTPUT_DIR"])
        filtered = filter_jobs(
            all_jobs,
            company=request.args.get("company", ""),
            category=request.args.get("category", ""),
            employment_type=request.args.get("employment_type", ""),
            query=request.args.get("q", ""),
        )
        page_data = paginate(
            [job.as_dict() for job in filtered],
            page=_int_arg("page", 1),
            page_size=_int_arg("page_size", 12),
        )
        return jsonify(page_data)

    @app.get("/api/jobs/<job_id>")
    def job_detail(job_id: str):
        for job in load_jobs(app.config["JDCLAW_OUTPUT_DIR"]):
            if job.id == job_id:
                return jsonify(job.as_dict())
        return jsonify({"error": "job not found"}), 404

    @app.post("/api/resumes/analyze")
    def analyze_resume():
        upload = request.files.get("resume")
        if not upload or not upload.filename:
            return jsonify({"error": "resume file is required"}), 400
        if not _is_supported_resume(upload.filename):
            return jsonify({"error": "only PDF or Word (.docx) resumes are supported"}), 400

        run_dir = _new_upload_dir(Path(app.config["JDCLAW_UPLOAD_DIR"]), upload.filename)
        filename = secure_filename(upload.filename) or "resume" + Path(upload.filename).suffix.lower()
        resume_path = run_dir / filename
        upload.save(resume_path)
        try:
            analysis = analyze_resume_file(resume_path, model=app.config["JDCLAW_MODEL"])
            analysis_path = save_resume_analysis(run_dir, analysis)
        except Exception as exc:
            return jsonify({"error": str(exc), "run_id": run_dir.name}), 500
        return jsonify(
            {
                "run_id": run_dir.name,
                "analysis_path": str(analysis_path),
                "analysis": analysis,
            }
        )

    @app.post("/api/agent/resume")
    def agent_resume_upload():
        upload = request.files.get("resume")
        if not upload or not upload.filename:
            return jsonify({"error": "resume file is required"}), 400
        if not _is_supported_resume(upload.filename):
            return jsonify({"error": "only PDF or Word (.docx) resumes are supported"}), 400

        session_dir = _agent_session_dir(Path(app.config["JDCLAW_UPLOAD_DIR"]), request.form.get("session_id"))
        filename = secure_filename(upload.filename) or "resume" + Path(upload.filename).suffix.lower()
        resume_path = session_dir / filename
        upload.save(resume_path)
        try:
            resume_text = extract_resume_text(resume_path)
        except Exception as exc:
            return jsonify({"error": str(exc), "session_id": session_dir.name}), 500
        write_text(session_dir / "resume_text.txt", resume_text + "\n")
        _write_agent_context(session_dir, {"resume": {"filename": filename, "path": str(resume_path)}})
        return jsonify({"session_id": session_dir.name, "filename": filename, "chars": len(resume_text)})

    @app.post("/api/agent/experiences")
    def agent_experience_upload():
        uploads = request.files.getlist("experiences")
        uploads = [item for item in uploads if item and item.filename]
        if not uploads:
            return jsonify({"error": "at least one experience file is required"}), 400
        for upload in uploads:
            if not _is_supported_resume(upload.filename):
                return jsonify({"error": "only PDF or Word (.docx) experience files are supported"}), 400

        session_dir = _agent_session_dir(Path(app.config["JDCLAW_UPLOAD_DIR"]), request.form.get("session_id"))
        experience_dir = session_dir / "experiences"
        experience_dir.mkdir(parents=True, exist_ok=True)
        saved = []
        combined = []
        for upload in uploads:
            filename = secure_filename(upload.filename) or "experience" + Path(upload.filename).suffix.lower()
            target = _unique_path(experience_dir / filename)
            upload.save(target)
            try:
                text = extract_resume_text(target)
            except Exception as exc:
                return jsonify({"error": f"{target.name}: {exc}", "session_id": session_dir.name}), 500
            saved.append({"filename": target.name, "path": str(target), "chars": len(text)})
            combined.append(f"## {target.name}\n{text}")
        existing = _read_text_if_exists(session_dir / "experience_text.txt")
        separator = "\n\n" if existing.strip() else ""
        write_text(session_dir / "experience_text.txt", existing + separator + "\n\n".join(combined) + "\n")
        _write_agent_context(session_dir, {"experiences": saved}, append_experiences=True)
        return jsonify({"session_id": session_dir.name, "files": saved})

    @app.post("/api/agent/chat")
    def agent_chat():
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        message = str(data.get("message") or "").strip()
        if not message:
            return jsonify({"error": "message is required"}), 400
        session_id = str(data.get("session_id") or "").strip()
        if not session_id:
            return jsonify({"error": "session_id is required after uploading resume or experience files"}), 400
        session_dir = _agent_session_dir(Path(app.config["JDCLAW_UPLOAD_DIR"]), session_id, create=False)
        if not session_dir.exists():
            return jsonify({"error": "agent session not found"}), 404
        resume_text = _read_text_if_exists(session_dir / "resume_text.txt")
        experience_text = _read_text_if_exists(session_dir / "experience_text.txt")
        if not resume_text.strip():
            return jsonify({"error": "please upload a resume before chatting with the agent"}), 400

        history_path = session_dir / "chat_history.json"
        history = _read_json_list(history_path)
        try:
            result = asyncio.run(
                _agent_chat_with_mcp(
                    output_dir=app.config["JDCLAW_OUTPUT_DIR"],
                    upload_dir=app.config["JDCLAW_UPLOAD_DIR"],
                    model=app.config["JDCLAW_MODEL"],
                    resume_text=resume_text,
                    experience_text=experience_text,
                    history=history,
                    user_message=message,
                )
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
        answer = str(result.get("answer") or "")
        history.extend([{"role": "user", "content": message}, {"role": "assistant", "content": answer}])
        write_text(history_path, json.dumps(history[-20:], ensure_ascii=False, indent=2) + "\n")
        return jsonify({"session_id": session_dir.name, "answer": answer, "mcp_calls": result.get("mcp_calls", [])})

    @app.post("/api/matches")
    def matches():
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        run_id = str(data.get("run_id") or "").strip()
        resume_analysis = data.get("resume_analysis")
        if not isinstance(resume_analysis, dict) and run_id:
            analysis_path = Path(app.config["JDCLAW_UPLOAD_DIR"]) / run_id / "resume_analysis.json"
            if not analysis_path.exists():
                return jsonify({"error": "resume analysis not found"}), 404
            resume_analysis = json.loads(analysis_path.read_text(encoding="utf-8")).get("analysis")
        if not isinstance(resume_analysis, dict):
            return jsonify({"error": "resume_analysis or run_id is required"}), 400

        all_jobs = load_jobs(app.config["JDCLAW_OUTPUT_DIR"])
        filtered_jobs = filter_jobs(
            all_jobs,
            company=str(data.get("company") or ""),
            category=str(data.get("category") or ""),
            employment_type=str(data.get("employment_type") or ""),
            query=str(data.get("q") or ""),
        )
        if not filtered_jobs:
            return jsonify({"error": "当前筛选条件下没有可匹配的 JD"}), 400

        try:
            report = match_resume_to_jobs(
                resume_analysis,
                filtered_jobs,
                model=app.config["JDCLAW_MODEL"],
            )
            report["match_filters"] = {
                "company": str(data.get("company") or ""),
                "category": str(data.get("category") or ""),
                "employment_type": str(data.get("employment_type") or ""),
                "q": str(data.get("q") or ""),
            }
            if run_id:
                report_path = Path(app.config["JDCLAW_UPLOAD_DIR"]) / run_id / "match_report.json"
                write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
                report["report_path"] = str(report_path)
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
        return jsonify(report)

    return app


def run_web(
    *,
    output_dir: str = "output",
    upload_dir: str = "resume_uploads",
    model: str = DEFAULT_DEEPSEEK_MODEL,
    host: str = "127.0.0.1",
    port: int = 5000,
    debug: bool = False,
) -> None:
    app = create_app(output_dir=output_dir, upload_dir=upload_dir, model=model)
    app.run(host=host, port=port, debug=debug)


def _int_arg(name: str, default: int) -> int:
    try:
        from flask import request

        return int(request.args.get(name, default))
    except (TypeError, ValueError):
        return default


def _new_upload_dir(root: Path, filename: str) -> Path:
    stem = safe_slug(Path(filename).stem, fallback="resume", max_len=40)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + stem
    path = root / run_id
    path.mkdir(parents=True, exist_ok=False)
    return path


def _agent_session_dir(root: Path, session_id: Any = "", *, create: bool = True) -> Path:
    root = root / "agent_sessions"
    raw = str(session_id or "").strip()
    name = safe_slug(raw, fallback="", max_len=80) if raw else ""
    if not name:
        name = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    path = root / name
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 1000):
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"too many files named like {path.name}")


def _read_text_if_exists(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _read_json_list(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_agent_context(session_dir: Path, update: Dict[str, Any], *, append_experiences: bool = False) -> None:
    path = session_dir / "context.json"
    context: Dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                context = loaded
        except json.JSONDecodeError:
            context = {}
    context["session_id"] = session_dir.name
    context["updated_at"] = datetime.now().isoformat()
    if append_experiences:
        if not isinstance(context.get("experiences"), list):
            context["experiences"] = []
        context["experiences"].extend(update.get("experiences", []))
    for key, value in update.items():
        if key != "experiences" or not append_experiences:
            context[key] = value
    write_text(path, json.dumps(context, ensure_ascii=False, indent=2) + "\n")


async def _agent_chat_with_mcp(
    *,
    output_dir: str,
    upload_dir: str,
    model: str,
    resume_text: str,
    experience_text: str,
    history: List[Dict[str, Any]],
    user_message: str,
) -> Dict[str, Any]:
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise RuntimeError("MCP support requires: pip install -e '.[agent]'") from exc

    notices: List[Dict[str, str]] = []

    def notify(service_name: str, tool_name: str) -> None:
        notices.append({"service": service_name, "tool": tool_name})

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "jdclaw",
            "mcp",
            "--output",
            output_dir,
            "--uploads",
            upload_dir,
            "--model",
            model,
        ],
        env=dict(os.environ),
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = _deepseek_tools((await session.list_tools()).tools)
            agent = MCPAgent(
                output_dir=output_dir,
                upload_dir=upload_dir,
                model=model,
                mcp_call_notifier=notify,
                pinned_message_count=3,
            )
            agent.messages = _agent_mcp_messages(
                resume_text=resume_text,
                experience_text=experience_text,
                history=history,
            )
            answer = await agent.answer(session, tools, user_message)
            return {"answer": answer, "mcp_calls": notices}


def _agent_mcp_messages(*, resume_text: str, experience_text: str, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    has_resume = bool(resume_text.strip())
    has_experience = bool(experience_text.strip())
    system = (
        "你是 JDClaw 简历修改 agent。你可以通过 MCP 工具调用 JDClaw 的全部能力，包括抓取 JD、解析 JD、"
        "筛选/读取岗位 JD、分析简历、匹配岗位，以及针对具体 JD 生成 Markdown 简历修改稿。"
        "本次对话已经由后端加载用户上传的简历和面试记录/个人经历，下面的“本次会话记忆”就是已上传材料的可信来源。"
        "用户询问自己的简历、面试记录、个人经历、上传材料或让你概括/读取这些信息时，必须直接基于本次会话记忆回答；不要调用 MCP 去查找这些上传文件，也不要说系统中没有找到。"
        "调用 analyze_resume_text、match_resume 或 tailor_resume_for_jd 等简历相关 MCP 工具时，必须把本次会话记忆里的已上传简历文本作为 resume_text 或 resume_analysis 参数显式传入；不要要求用户重新粘贴简历，也不要让 MCP 根据会话、文件名或路径自行查找。"
        "只有当本次会话记忆明确显示对应材料为空时，才可以说明用户还没有上传该类材料。"
        "如果用户询问岗位、JD、匹配或目标岗位要求，必须优先调用 MCP 工具获取真实数据；不要声称你无法访问 JDClaw 岗位数据。"
        "当用户需要岗位或 JD 数据时，你必须调用 JDClaw MCP 服务；不要声称无法主动获取 JD，也不要用典型 JD 代替真实工具结果。"
        "修改简历时只能基于用户上传的简历、个人经历/面试记录和 MCP 工具返回的 JD 信息，不要编造不存在的公司、项目、指标或经历。"
        "如果缺少目标岗位、方向或证据，请先指出缺口并给出可执行问题。"
    )
    context = f"""本次会话记忆：
- 简历状态：{"已上传并成功提取文本" if has_resume else "未上传或未成功提取文本"}
- 面试记录/个人经历状态：{"已上传并成功提取文本" if has_experience else "暂无"}

已上传简历文本：
{resume_text[:24000] if has_resume else "（暂无）"}

已上传个人经历/面试记录：
{experience_text[:24000] if has_experience else "（暂无）"}
"""
    kept_history = [item for item in history[-12:] if item.get("role") in {"user", "assistant"}]
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": context},
        {"role": "assistant", "content": "我会基于已上传材料，并在需要 JD 或匹配数据时调用 JDClaw MCP 工具。"},
        *kept_history,
    ]


def _is_supported_resume(filename: str) -> bool:
    return Path(filename).suffix.lower() in {".pdf", ".docx"}


INDEX_HTML = r"""
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>JDClaw</title>
  <style>
    :root {
      --bg: #f6f7f9;
      --panel: #ffffff;
      --text: #1d2433;
      --muted: #667085;
      --line: #d9dee7;
      --accent: #176f6b;
      --accent-2: #d64f2a;
      --tag: #edf3f2;
      --warn: #8a4b18;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    header {
      height: 64px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 24px;
      border-bottom: 1px solid var(--line);
      background: var(--panel);
      position: sticky;
      top: 0;
      z-index: 5;
    }
    h1 { font-size: 20px; margin: 0; letter-spacing: 0; }
    .header-actions { display: flex; align-items: center; gap: 12px; }
    .agent-button {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      min-width: 128px;
      height: 40px;
      padding: 0 14px;
      border-radius: 999px;
      background: var(--accent);
      color: #fff;
      text-decoration: none;
      font-weight: 800;
      box-shadow: 0 8px 18px rgba(23, 111, 107, .22);
      white-space: nowrap;
    }
    .agent-button::before {
      content: "AI";
      display: inline-grid;
      place-items: center;
      width: 26px;
      height: 26px;
      border-radius: 50%;
      background: #fff;
      color: var(--accent);
      font-size: 11px;
      font-weight: 900;
    }
    .agent-button:hover { background: #125d59; }
    main {
      display: grid;
      grid-template-columns: 260px minmax(520px, 1.25fr) 460px;
      gap: 16px;
      padding: 16px;
    }
    aside, section {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      min-width: 0;
    }
    aside { padding: 16px; height: calc(100vh - 96px); position: sticky; top: 80px; }
    section { padding: 16px; }
    .filters { display: grid; gap: 10px; }
    .field { display: grid; gap: 6px; min-width: 0; }
    label { display: block; color: var(--muted); font-size: 12px; margin: 0; }
    input, select, button {
      width: 100%;
      height: 36px;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 0 10px;
      background: #fff;
      color: var(--text);
      font: inherit;
    }
    button {
      cursor: pointer;
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
      font-weight: 600;
    }
    button.secondary {
      background: #fff;
      color: var(--accent);
    }
    button:disabled { opacity: .55; cursor: not-allowed; }
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 12px;
    }
    .list {
      display: grid;
      gap: 10px;
    }
    .job {
      display: block;
      color: inherit;
      text-decoration: none;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      background: #fff;
    }
    .job:hover { border-color: var(--accent); }
    .job-title {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      font-weight: 700;
    }
    .meta { color: var(--muted); font-size: 12px; margin-top: 4px; }
    .summary { margin-top: 8px; color: #344054; }
    .tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .tag {
      background: var(--tag);
      color: #28524f;
      border-radius: 999px;
      padding: 2px 8px;
      font-size: 12px;
      max-width: 100%;
      overflow-wrap: anywhere;
    }
    .pager {
      display: grid;
      grid-template-columns: 88px 1fr 88px;
      gap: 8px;
      align-items: center;
      margin-top: 12px;
    }
    .pager span { text-align: center; color: var(--muted); }
    .match h2 { margin: 0 0 8px; font-size: 18px; }
    .match h3 { margin: 16px 0 6px; font-size: 14px; }
    .match h3 a { color: var(--text); text-decoration: none; }
    .match h3 a:hover { color: var(--accent); }
    .match ul { padding-left: 18px; margin: 6px 0; }
    .match-note { color: var(--muted); font-size: 12px; margin: -2px 0 10px; }
    .upload-box {
      border: 1px dashed var(--line);
      border-radius: 8px;
      padding: 12px;
      margin-bottom: 12px;
    }
    .drop-zone {
      display: grid;
      place-items: center;
      min-height: 112px;
      border: 1px dashed var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      color: var(--muted);
      text-align: center;
      padding: 14px;
      cursor: pointer;
    }
    .drop-zone:hover, .drop-zone.dragging {
      border-color: var(--accent);
      background: #f2faf8;
      color: var(--text);
    }
    .drop-zone strong { color: var(--text); }
    .drop-zone input { display: none; }
    .selected-file { color: var(--text); font-size: 12px; margin-top: 8px; min-height: 18px; overflow-wrap: anywhere; }
    .status { color: var(--muted); margin: 8px 0; min-height: 20px; }
    .error { color: #b42318; }
    .score { color: var(--accent-2); font-weight: 800; }
    .match-item {
      border-top: 1px solid var(--line);
      padding: 12px 0;
    }
    @media (max-width: 1120px) {
      main { grid-template-columns: 260px minmax(0, 1fr); }
      .match { grid-column: 1 / -1; }
    }
    @media (max-width: 760px) {
      header { height: auto; align-items: flex-start; gap: 8px; padding: 12px; flex-direction: column; }
      .header-actions { width: 100%; justify-content: space-between; }
      .agent-button { min-width: 122px; }
      main { grid-template-columns: 1fr; padding: 12px; }
      aside { height: auto; position: static; }
    }
  </style>
</head>
<body>
  <header>
    <h1>JDClaw</h1>
    <div class="header-actions">
      <a class="agent-button" href="/agent" aria-label="打开简历AI助手">简历AI助手</a>
      <div id="meta" class="meta">加载中...</div>
    </div>
  </header>
  <main>
    <aside>
      <div class="filters">
        <div class="field">
          <label for="company">公司</label>
          <select id="company"></select>
        </div>
        <div class="field">
          <label for="category">岗位类别</label>
          <select id="category"></select>
        </div>
        <div class="field">
          <label for="employmentType">岗位性质</label>
          <select id="employmentType"></select>
        </div>
        <div class="field">
          <label for="query">关键词</label>
          <input id="query" placeholder="产品、物流、AI、SQL">
        </div>
        <button id="search">筛选</button>
        <button id="reset" class="secondary">重置</button>
      </div>
    </aside>

    <section>
      <div class="toolbar">
        <strong id="count">岗位列表</strong>
        <span class="meta" id="hint">点击岗位进入详情页</span>
      </div>
      <div id="jobs" class="list"></div>
      <div class="pager">
        <button id="prev" class="secondary">上一页</button>
        <span id="pageInfo">-</span>
        <button id="next" class="secondary">下一页</button>
      </div>
    </section>

    <section class="match">
      <div class="upload-box">
        <h2>简历匹配</h2>
        <p class="match-note">如果已有筛选，系统会只对筛选后的所有岗位进行匹配，让推荐更贴近你的兴趣。</p>
        <label id="dropZone" class="drop-zone" for="resume">
          <input id="resume" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document">
          <span><strong>拖拽简历到这里</strong><br>或点击选择 PDF / Word（.docx）文件</span>
        </label>
        <div id="selectedFile" class="selected-file"></div>
        <div style="height: 8px"></div>
        <button id="analyze">解析并匹配</button>
        <div id="resumeStatus" class="status"></div>
      </div>
      <div id="matches"></div>
    </section>
  </main>

  <script>
    const state = { page: 1, pageSize: 12, runId: null, resumeAnalysis: null, matchItems: [], matchVisible: 3 };
    const $ = (id) => document.getElementById(id);

    async function api(path, options) {
      const response = await fetch(path, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '请求失败');
      return data;
    }

    async function loadMeta() {
      const data = await api('/api/meta');
      $('meta').textContent = `${data.total_jobs} 个 JD · ${data.model}`;
      $('company').innerHTML = '<option value="">全部公司</option>' + data.companies.map(v => `<option value="${escapeHtml(v.key)}">${escapeHtml(v.label)}</option>`).join('');
      $('category').innerHTML = '<option value="">全部类别</option>' + data.categories.map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
      $('employmentType').innerHTML = '<option value="">全部性质</option>' + data.employment_types.map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
    }

    async function loadJobs() {
      const params = new URLSearchParams({
        page: state.page,
        page_size: state.pageSize,
        company: $('company').value,
        category: $('category').value,
        employment_type: $('employmentType').value,
        q: $('query').value.trim()
      });
      const data = await api('/api/jobs?' + params.toString());
      state.pageSize = data.page_size;
      $('count').textContent = `岗位列表 · ${data.total} 个`;
      $('pageInfo').textContent = data.total_pages ? `${data.page} / ${data.total_pages}` : '0 / 0';
      $('prev').disabled = data.page <= 1;
      $('next').disabled = data.page >= data.total_pages;
      $('jobs').innerHTML = data.items.map(renderJob).join('') || '<p class="meta">没有匹配的岗位。</p>';
    }

    function renderJob(job) {
      const skills = (job.skills || []).slice(0, 5).map(skill => `<span class="tag">${escapeHtml(skill)}</span>`).join('');
      return `<a class="job" href="/jobs/${encodeURIComponent(job.id)}">
        <div class="job-title"><span>${escapeHtml(job.title)}</span><span class="tag">${escapeHtml(job.category)}</span></div>
        <div class="meta">${escapeHtml(job.company_label || job.company || '未知公司')} · ${escapeHtml(job.employment_type || '正式')} · ${escapeHtml(job.experience || '经验不限')} · ${escapeHtml(job.education || '学历不限')}</div>
        <div class="summary">${escapeHtml(job.summary || '').slice(0, 180)}</div>
        <div class="tags">${skills}</div>
      </a>`;
    }

    async function analyzeAndMatch() {
      const file = $('resume').files[0];
      if (!file) {
        setStatus('请先选择 PDF 或 Word（.docx）简历。', true);
        return;
      }
      $('analyze').disabled = true;
      $('matches').innerHTML = '';
      try {
        setStatus('正在上传并解析简历...');
        const form = new FormData();
        form.append('resume', file);
        const analysis = await api('/api/resumes/analyze', { method: 'POST', body: form });
        state.runId = analysis.run_id;
        state.resumeAnalysis = analysis.analysis && analysis.analysis.analysis ? analysis.analysis.analysis : null;
        setStatus('简历解析完成，正在匹配 JD...');
        const report = await api('/api/matches', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ run_id: state.runId, resume_analysis: state.resumeAnalysis, ...currentFilters() })
        });
        setStatus(`匹配完成，共评估 ${report.jd_count} 个 JD${activeFilterText() ? '（当前筛选范围）' : ''}。`);
        state.matchItems = sortMatches(report.deepseek_match.best_matches || []);
        state.matchVisible = 3;
        renderMatches();
      } catch (error) {
        setStatus(error.message, true);
      } finally {
        $('analyze').disabled = false;
      }
    }

    function currentFilters() {
      return {
        company: $('company').value,
        category: $('category').value,
        employment_type: $('employmentType').value,
        q: $('query').value.trim()
      };
    }

    function activeFilterText() {
      const filters = currentFilters();
      return filters.company || filters.category || filters.employment_type || filters.q;
    }

    function renderMatches() {
      const items = state.matchItems.slice(0, state.matchVisible);
      const hasMore = state.matchVisible < state.matchItems.length;
      $('matches').innerHTML = '<h2>推荐岗位</h2>' + (items.map(item => {
        const title = `${escapeHtml(item.rank)}. ${escapeHtml(item.company || '')} ${escapeHtml(item.title || '')}`;
        const heading = item.job_id
          ? `<a href="/jobs/${encodeURIComponent(item.job_id)}">${title}</a>`
          : title;
        return `
        <div class="match-item">
          <h3>${heading} <span class="score">${escapeHtml(item.score)}</span></h3>
          <div class="meta">${escapeHtml(item.match_level || '')} · ${escapeHtml(item.jd_path || '')}</div>
          <p>${escapeHtml(item.application_angle || '')}</p>
          <strong>匹配原因</strong>${renderList(item.why_match)}
          <strong>风险</strong>${renderList(item.risks)}
        </div>`;
      }).join('') || '<p class="meta">没有匹配结果。</p>') + (hasMore ? '<button id="moreMatches" class="secondary">更多</button>' : '');
      if (hasMore) {
        $('moreMatches').addEventListener('click', () => {
          state.matchVisible += 3;
          renderMatches();
        });
      }
    }

    function sortMatches(items) {
      return [...items].sort((a, b) => scoreValue(b.score) - scoreValue(a.score));
    }

    function scoreValue(value) {
      const matched = String(value ?? '').match(/\d+(\.\d+)?/);
      return matched ? Number(matched[0]) : 0;
    }

    function renderList(values) {
      if (!values || !values.length) return '<p class="meta">无</p>';
      return '<ul>' + values.map(v => `<li>${escapeHtml(v)}</li>`).join('') + '</ul>';
    }

    function setStatus(message, isError) {
      $('resumeStatus').textContent = message;
      $('resumeStatus').className = 'status' + (isError ? ' error' : '');
    }

    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    $('search').addEventListener('click', () => { state.page = 1; loadJobs(); });
    $('reset').addEventListener('click', () => {
      $('company').value = '';
      $('category').value = '';
      $('employmentType').value = '';
      $('query').value = '';
      state.page = 1;
      loadJobs();
    });
    $('prev').addEventListener('click', () => { state.page -= 1; loadJobs(); });
    $('next').addEventListener('click', () => { state.page += 1; loadJobs(); });
    $('query').addEventListener('keydown', event => { if (event.key === 'Enter') { state.page = 1; loadJobs(); }});
    function resetResumeState() {
      state.runId = null;
      state.resumeAnalysis = null;
      state.matchItems = [];
      state.matchVisible = 3;
      $('matches').innerHTML = '';
      $('selectedFile').textContent = $('resume').files[0] ? `已选择：${$('resume').files[0].name}` : '';
      setStatus('');
    }

    $('resume').addEventListener('change', resetResumeState);
    $('dropZone').addEventListener('dragover', event => {
      event.preventDefault();
      $('dropZone').classList.add('dragging');
    });
    $('dropZone').addEventListener('dragleave', () => {
      $('dropZone').classList.remove('dragging');
    });
    $('dropZone').addEventListener('drop', event => {
      event.preventDefault();
      $('dropZone').classList.remove('dragging');
      if (event.dataTransfer.files.length) {
        $('resume').files = event.dataTransfer.files;
        resetResumeState();
      }
    });
    $('analyze').addEventListener('click', analyzeAndMatch);

    loadMeta().then(loadJobs).catch(error => {
      $('meta').textContent = error.message;
    });
  </script>
</body>
</html>
"""


AGENT_HTML = r"""
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>JDClaw Agent</title>
  <style>
    :root {
      --bg: #f6f7f9;
      --panel: #ffffff;
      --text: #1d2433;
      --muted: #667085;
      --line: #d9dee7;
      --accent: #176f6b;
      --accent-2: #d64f2a;
      --soft: #edf3f2;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--bg); color: var(--text); font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    header { height: 64px; display: flex; align-items: center; justify-content: space-between; padding: 0 24px; border-bottom: 1px solid var(--line); background: var(--panel); position: sticky; top: 0; z-index: 5; }
    a { color: var(--accent); text-decoration: none; }
    h1 { margin: 0; font-size: 20px; letter-spacing: 0; }
    main { display: grid; grid-template-columns: 340px minmax(0, 1fr); gap: 16px; padding: 16px; height: calc(100vh - 64px); min-height: 620px; }
    aside, section { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; min-width: 0; }
    aside { padding: 16px; overflow: auto; }
    section { display: grid; grid-template-rows: 1fr auto; overflow: hidden; }
    h2 { margin: 0 0 12px; font-size: 16px; }
    label { display: block; color: var(--muted); font-size: 12px; margin: 14px 0 6px; }
    input, textarea, button { width: 100%; border: 1px solid var(--line); border-radius: 6px; background: #fff; color: var(--text); font: inherit; }
    input { height: 36px; padding: 0 10px; }
    textarea { min-height: 72px; resize: vertical; padding: 10px; }
    button { height: 38px; padding: 0 12px; cursor: pointer; background: var(--accent); color: #fff; border-color: var(--accent); font-weight: 700; }
    button.secondary { background: #fff; color: var(--accent); }
    button:disabled { opacity: .55; cursor: not-allowed; }
    .upload-box { border: 1px dashed var(--line); border-radius: 8px; padding: 12px; margin-bottom: 14px; background: #fbfcfd; }
    .hidden-file-input { display: none; }
    .confirm-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
    .confirm-actions[hidden], .status[hidden] { display: none; }
    .status { min-height: 20px; margin-top: 8px; color: var(--muted); overflow-wrap: anywhere; }
    .error { color: #b42318; }
    .file-list { margin: 8px 0 0; padding-left: 18px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
    .chat-log { padding: 16px; overflow: auto; display: flex; flex-direction: column; gap: 12px; }
    .message { max-width: min(760px, 92%); border: 1px solid var(--line); border-radius: 8px; padding: 12px; white-space: pre-wrap; overflow-wrap: anywhere; }
    .message.user { align-self: flex-end; background: var(--soft); border-color: #c7d8d5; }
    .message.agent { align-self: flex-start; background: #fff; }
    .composer { border-top: 1px solid var(--line); padding: 12px; display: grid; grid-template-columns: 1fr 120px; gap: 10px; background: var(--panel); }
    .composer textarea { min-height: 52px; max-height: 160px; }
    .quick-actions { display: grid; grid-template-columns: 1fr; gap: 8px; margin-top: 10px; }
    .meta { color: var(--muted); font-size: 12px; }
    @media (max-width: 820px) {
      header { height: auto; align-items: flex-start; gap: 8px; padding: 12px; flex-direction: column; }
      main { grid-template-columns: 1fr; height: auto; min-height: 0; padding: 12px; }
      section { min-height: 620px; }
      .composer { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <a href="/">返回首页</a>
    <h1>JDClaw Agent</h1>
    <span class="meta" id="sessionMeta">未创建会话</span>
  </header>
  <main>
    <aside>
      <div class="upload-box">
        <h2>简历</h2>
        <button id="uploadResume">上传简历</button>
        <input id="resumeFile" class="hidden-file-input" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document">
        <div id="resumePending" class="status" hidden></div>
        <div id="resumeConfirmActions" class="confirm-actions" hidden>
          <button id="confirmResume">确认</button>
          <button id="cancelResume" class="secondary">取消</button>
        </div>
        <div id="resumeStatus" class="status"></div>
      </div>
      <div class="upload-box">
        <h2>个人经历</h2>
        <button id="uploadExperiences">上传其他个人材料</button>
        <input id="experienceFiles" class="hidden-file-input" type="file" multiple accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document">
        <div id="experiencePending" class="status" hidden></div>
        <div id="experienceConfirmActions" class="confirm-actions" hidden>
          <button id="confirmExperiences">确认</button>
          <button id="cancelExperiences" class="secondary">取消</button>
        </div>
        <ul id="experienceList" class="file-list"></ul>
        <div id="experienceStatus" class="status"></div>
      </div>
      <div class="quick-actions">
        <button class="secondary" data-prompt="请基于我的简历和个人经历，指出最应该修改的 5 个地方。">诊断简历</button>
        <button class="secondary" data-prompt="请把我的项目经历改写成更适合互联网岗位的简历表达，要求保留真实证据。">改写项目经历</button>
        <button class="secondary" data-prompt="请输出一版完整 Markdown 简历修改稿，并说明哪些内容来自个人经历记录。">生成完整版本</button>
      </div>
    </aside>
    <section>
      <div id="chatLog" class="chat-log">
        <div class="message agent">上传简历后，可以继续上传多份其他个人材料，然后告诉我你想投递的岗位方向或希望修改的简历部分。</div>
      </div>
      <div class="composer">
        <textarea id="message" placeholder="例如：帮我把这份简历改成 AI 产品经理方向，重点补强项目成果"></textarea>
        <button id="send">发送</button>
      </div>
    </section>
  </main>
  <script>
    const state = {
      sessionId: localStorage.getItem('jdclaw_agent_session') || '',
      pendingResume: null,
      pendingExperiences: []
    };
    const $ = (id) => document.getElementById(id);

    function setSession(id) {
      if (!id) return;
      state.sessionId = id;
      localStorage.setItem('jdclaw_agent_session', id);
      $('sessionMeta').textContent = `会话 ${id}`;
    }
    setSession(state.sessionId);

    async function api(path, options) {
      const response = await fetch(path, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '请求失败');
      return data;
    }

    function chooseResume() {
      $('resumeFile').value = '';
      $('resumeFile').click();
    }

    function chooseExperiences() {
      $('experienceFiles').value = '';
      $('experienceFiles').click();
    }

    function stageResume() {
      const file = $('resumeFile').files[0];
      if (!file) return;
      state.pendingResume = file;
      setStatus('resumeStatus', '');
      $('resumePending').textContent = `待上传：${file.name}`;
      $('resumePending').hidden = false;
      $('resumeConfirmActions').hidden = false;
    }

    function stageExperiences() {
      const files = [...$('experienceFiles').files];
      if (!files.length) return;
      state.pendingExperiences = files;
      setStatus('experienceStatus', '');
      $('experiencePending').textContent = `待上传：${files.map(file => file.name).join('、')}`;
      $('experiencePending').hidden = false;
      $('experienceConfirmActions').hidden = false;
    }

    function cancelResume() {
      state.pendingResume = null;
      $('resumeFile').value = '';
      $('resumePending').hidden = true;
      $('resumeConfirmActions').hidden = true;
      setStatus('resumeStatus', '已取消上传。');
    }

    function cancelExperiences() {
      state.pendingExperiences = [];
      $('experienceFiles').value = '';
      $('experiencePending').hidden = true;
      $('experienceConfirmActions').hidden = true;
      setStatus('experienceStatus', '已取消上传。');
    }

    async function uploadResume() {
      const file = state.pendingResume;
      if (!file) return setStatus('resumeStatus', '请选择 PDF 或 Word（.docx）简历。', true);
      $('uploadResume').disabled = true;
      $('confirmResume').disabled = true;
      $('cancelResume').disabled = true;
      try {
        setStatus('resumeStatus', '正在上传并提取文本...');
        const form = new FormData();
        form.append('resume', file);
        if (state.sessionId) form.append('session_id', state.sessionId);
        const data = await api('/api/agent/resume', { method: 'POST', body: form });
        setSession(data.session_id);
        setStatus('resumeStatus', `已上传 ${data.filename}，提取 ${data.chars} 字。`);
        state.pendingResume = null;
        $('resumeFile').value = '';
        $('resumePending').hidden = true;
        $('resumeConfirmActions').hidden = true;
      } catch (error) {
        setStatus('resumeStatus', error.message, true);
      } finally {
        $('uploadResume').disabled = false;
        $('confirmResume').disabled = false;
        $('cancelResume').disabled = false;
      }
    }

    async function uploadExperiences() {
      const files = state.pendingExperiences;
      if (!files.length) return setStatus('experienceStatus', '请选择至少一个 PDF 或 Word（.docx）文件。', true);
      $('uploadExperiences').disabled = true;
      $('confirmExperiences').disabled = true;
      $('cancelExperiences').disabled = true;
      try {
        setStatus('experienceStatus', '正在上传并提取经历文本...');
        const form = new FormData();
        files.forEach(file => form.append('experiences', file));
        if (state.sessionId) form.append('session_id', state.sessionId);
        const data = await api('/api/agent/experiences', { method: 'POST', body: form });
        setSession(data.session_id);
        $('experienceList').innerHTML += data.files.map(file => `<li>${escapeHtml(file.filename)} · ${file.chars} 字</li>`).join('');
        setStatus('experienceStatus', `已上传 ${data.files.length} 个文件。`);
        state.pendingExperiences = [];
        $('experienceFiles').value = '';
        $('experiencePending').hidden = true;
        $('experienceConfirmActions').hidden = true;
      } catch (error) {
        setStatus('experienceStatus', error.message, true);
      } finally {
        $('uploadExperiences').disabled = false;
        $('confirmExperiences').disabled = false;
        $('cancelExperiences').disabled = false;
      }
    }

    async function sendMessage() {
      const message = $('message').value.trim();
      if (!message) return;
      if (!state.sessionId) {
        addMessage('agent', '请先上传简历，再开始对话。');
        return;
      }
      $('message').value = '';
      addMessage('user', message);
      $('send').disabled = true;
      const waiting = addMessage('agent', '正在生成...');
      try {
        const data = await api('/api/agent/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: state.sessionId, message })
        });
        waiting.textContent = data.answer || '没有返回内容。';
        if (data.mcp_calls && data.mcp_calls.length) {
          const calls = data.mcp_calls.map(call => `${call.service} / ${call.tool}`).join('\n');
          addMessage('agent', `MCP 调用：\n${calls}`);
        }
      } catch (error) {
        waiting.textContent = error.message;
        waiting.classList.add('error');
      } finally {
        $('send').disabled = false;
      }
    }

    function addMessage(role, text) {
      const node = document.createElement('div');
      node.className = `message ${role}`;
      node.textContent = text;
      $('chatLog').appendChild(node);
      $('chatLog').scrollTop = $('chatLog').scrollHeight;
      return node;
    }

    function setStatus(id, message, isError) {
      $(id).textContent = message || '';
      $(id).className = 'status' + (isError ? ' error' : '');
    }

    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    $('uploadResume').addEventListener('click', chooseResume);
    $('uploadExperiences').addEventListener('click', chooseExperiences);
    $('resumeFile').addEventListener('change', stageResume);
    $('experienceFiles').addEventListener('change', stageExperiences);
    $('confirmResume').addEventListener('click', uploadResume);
    $('cancelResume').addEventListener('click', cancelResume);
    $('confirmExperiences').addEventListener('click', uploadExperiences);
    $('cancelExperiences').addEventListener('click', cancelExperiences);
    $('send').addEventListener('click', sendMessage);
    $('message').addEventListener('keydown', event => {
      if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) sendMessage();
    });
    document.querySelectorAll('[data-prompt]').forEach(button => {
      button.addEventListener('click', () => {
        $('message').value = button.dataset.prompt;
        $('message').focus();
      });
    });
  </script>
</body>
</html>
"""


DETAIL_HTML = r"""
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>JD Detail</title>
  <style>
    :root {
      --bg: #f6f7f9;
      --panel: #ffffff;
      --text: #1d2433;
      --muted: #667085;
      --line: #d9dee7;
      --accent: #176f6b;
      --tag: #edf3f2;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    header {
      height: 64px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 24px;
      border-bottom: 1px solid var(--line);
      background: var(--panel);
      position: sticky;
      top: 0;
    }
    a { color: var(--accent); text-decoration: none; }
    main {
      max-width: 980px;
      margin: 0 auto;
      padding: 20px;
    }
    article {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 24px;
    }
    h1 { margin: 0; font-size: 24px; letter-spacing: 0; }
    h2 { margin: 22px 0 8px; font-size: 16px; }
    .meta { color: var(--muted); margin-top: 8px; }
    ul { padding-left: 20px; }
    li { margin: 6px 0; }
    .tags { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    .tag {
      background: var(--tag);
      color: #28524f;
      border-radius: 999px;
      padding: 3px 10px;
      font-size: 12px;
    }
    .error { color: #b42318; }
  </style>
</head>
<body>
  <header>
    <a href="/">← 返回 JD 列表</a>
    <span class="meta">JDClaw</span>
  </header>
  <main>
    <article id="detail">
      <p class="meta">加载中...</p>
    </article>
  </main>
  <script>
    const jobId = {{ job_id|tojson }};
    async function loadDetail() {
      const detail = document.getElementById('detail');
      try {
        const response = await fetch('/api/jobs/' + encodeURIComponent(jobId));
        const job = await response.json();
        if (!response.ok) throw new Error(job.error || '岗位不存在');
        detail.innerHTML = `<h1>${escapeHtml(job.title)}</h1>
          <div class="meta">${escapeHtml(job.company_label || job.company || '未知公司')} · ${escapeHtml(job.category)} · ${escapeHtml(job.employment_type || '正式')} · ${escapeHtml(job.location || '地点不限')} · ${escapeHtml(job.path)}</div>
          <h2>摘要</h2><p>${escapeHtml(job.summary || '无')}</p>
          <h2>职责</h2>${renderList(job.responsibilities)}
          <h2>要求</h2>${renderList(job.requirements)}
          <h2>技能</h2><div class="tags">${(job.skills || []).map(v => `<span class="tag">${escapeHtml(v)}</span>`).join('') || '<span class="meta">无</span>'}</div>
          <h2>其他</h2>
          <p>经验：${escapeHtml(job.experience || '不限')}</p>
          <p>学历：${escapeHtml(job.education || '不限')}</p>
          <p>类型：${escapeHtml(job.job_type || job.employment_type || '未注明')}</p>`;
      } catch (error) {
        detail.innerHTML = `<p class="error">${escapeHtml(error.message)}</p>`;
      }
    }
    function renderList(values) {
      if (!values || !values.length) return '<p class="meta">无</p>';
      return '<ul>' + values.map(v => `<li>${escapeHtml(v)}</li>`).join('') + '</ul>';
    }
    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }
    loadDetail();
  </script>
</body>
</html>
"""
