# JDClaw

JDClaw crawls job description HTML from company recruiting sites and saves each JD into its own folder.

Default output layout:

```text
output/
  bytedance/
    job-title-123456/
      content.html
  tencent/
    job-title-123456/
      content.html
  alibaba/
    job-title-123456/
      content.html
```

## Usage

```bash
python -m jdclaw crawl --company bytedance --limit 10 --output output
python -m jdclaw crawl --company all --limit 20 --output output
python -m jdclaw crawl --company all --since 2026-05-15 --output output
python -m jdclaw crawl --company tencent --incremental --output output
python -m jdclaw crawl --company tencent --incremental --limit 50 --output output
python -m jdclaw parse --output output
python -m jdclaw parse --output output --company alibaba
python -m jdclaw parse --path output/alibaba/job-title-123456
python -m jdclaw web --output output
python -m jdclaw mcp --output output --uploads resume_uploads
python -m jdclaw agent --output output --uploads resume_uploads
```

Python API:

```python
from jdclaw import crawl_company, parse_output

results = crawl_company("bytedance", limit=10, output_dir="output")
parsed_results = parse_output("output")
```

Incremental crawls keep their de-duplication state in `output/.jdclaw_state.json`.
Alibaba campus crawls automatically use the currently published recruitment batch from the official batch endpoint and crawl each current job category. Set `ALIBABA_CAMPUS_CATEGORIES` to a comma-separated list, such as `1`, to crawl specific categories.
Bytedance campus crawls use the current 2027 campus recruitment project by default. Set `BYTEDANCE_CAMPUS_PROJECT_IDS` to a comma-separated list to crawl specific Bytedance campus projects. Set `BYTEDANCE_CAMPUS_CATEGORY_IDS` to a comma-separated list to match category filters from the Bytedance URL, such as `6704215864629004552,6704215864591255820,6704216224387041544,6704215924712409352` for the product category URL.
Tencent does not expose reliable post dates, so `--since` uses the same output/state de-duplication behavior as `--incremental` for Tencent while date-aware companies still filter by publish date.

## Parse Saved JDs

JDClaw can call DeepSeek to parse saved `content.html` files into structured JSON. Set your API key first:

```bash
export DEEPSEEK_API_KEY=...
```

Parsing saves `parsed.json` next to each JD's `content.html`. Existing `parsed.json` files are skipped unless `--overwrite` is provided.

## Web UI

Install the web dependencies, then start the local site:

```bash
python -m pip install -e ".[web]"
python -m jdclaw web --output output
python -m jdclaw mcp --output output --uploads resume_uploads
python -m jdclaw agent --output output --uploads resume_uploads
```

Open `http://127.0.0.1:5000` to browse parsed JDs, filter by company or category, upload a PDF or Word (.docx) resume, and get DeepSeek-ranked JD matches. Uploaded resumes and match reports are stored in `resume_uploads/`, which is ignored by Git.

The crawler uses official JSON endpoints when they are available. If an endpoint is blocked or changed, it can fall back to Playwright-rendered pages:

```bash
python -m pip install -e ".[browser]"
python -m playwright install chromium
```

## MCP and CLI Agent

Install the agent dependencies, set your DeepSeek key, then start either the MCP server or the interactive CLI agent:

```bash
python -m pip install -e ".[agent]"
export DEEPSEEK_API_KEY=...
python -m jdclaw mcp --output output --uploads resume_uploads
python -m jdclaw agent --output output --uploads resume_uploads
```

The MCP server exposes tools for crawling JDs, parsing saved JD HTML, listing and reading parsed JDs, analyzing resumes, matching resumes to filtered jobs, and generating Markdown resume drafts tailored to a target JD. The CLI agent starts the local MCP server over stdio and lets DeepSeek decide which JDClaw tools to call during the conversation.

## Add a Company

Create a new adapter implementing `list_jobs()` and `fetch_job_html()`, then register it in `jdclaw/adapters/__init__.py`.
