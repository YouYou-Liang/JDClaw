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
```

Python API:

```python
from jdclaw import crawl_company

results = crawl_company("bytedance", limit=10, output_dir="output")
```

Incremental crawls keep their de-duplication state in `output/.jdclaw_state.json`.
Tencent detail pages are rendered per JD so the crawler can use dates from the JD page when the page exposes them.
For Tencent daily updates, use `--incremental` instead of `--since`: Tencent does not expose reliable post dates, so the crawler scans the current listing pages and saves only job IDs not already present in `output` or the state file.

The crawler uses official JSON endpoints when they are available. If an endpoint is blocked or changed, it can fall back to Playwright-rendered pages:

```bash
python -m pip install -e ".[browser]"
python -m playwright install chromium
```

## Add a Company

Create a new adapter implementing `list_jobs()` and `fetch_job_html()`, then register it in `jdclaw/adapters/__init__.py`.
