import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from .deepseek import DEFAULT_DEEPSEEK_MODEL
from .matcher import (
    CATEGORIES,
    EMPLOYMENT_TYPES,
    filter_jobs,
    load_jobs,
    match_resume_to_jobs,
    paginate,
)
from .resume import analyze_resume_file, save_resume_analysis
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
    label { display: block; color: var(--muted); font-size: 12px; margin: 14px 0 6px; }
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
      main { grid-template-columns: 1fr; padding: 12px; }
      aside { height: auto; position: static; }
    }
  </style>
</head>
<body>
  <header>
    <h1>JDClaw</h1>
    <div id="meta" class="meta">加载中...</div>
  </header>
  <main>
    <aside>
      <label for="company">公司</label>
      <select id="company"></select>
      <label for="category">岗位类别</label>
      <select id="category"></select>
      <label for="employmentType">岗位性质</label>
      <select id="employmentType"></select>
      <label for="query">关键词</label>
      <input id="query" placeholder="产品、物流、AI、SQL">
      <button id="search">筛选</button>
      <div style="height: 8px"></div>
      <button id="reset" class="secondary">重置</button>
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
