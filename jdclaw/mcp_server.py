import argparse
from typing import Any, Dict, Optional

from .deepseek import DEFAULT_DEEPSEEK_MODEL
from . import mcp_tools


def create_mcp(
    *,
    output_dir: str = "output",
    upload_dir: str = "resume_uploads",
    model: str = DEFAULT_DEEPSEEK_MODEL,
):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("MCP support requires: pip install -e '.[agent]'") from exc

    server = FastMCP("JDClaw MCP", json_response=True)

    def out(value: str) -> str:
        return value or output_dir

    def uploads(value: str) -> str:
        return value or upload_dir

    def llm(value: str) -> str:
        return value or model

    @server.tool()
    def crawl_jobs(
        company: str,
        limit: Optional[int] = None,
        since: str = "",
        incremental: bool = False,
        output_dir: str = "",
        state_path: str = "",
        page_size: int = 20,
        max_pages: int = 50,
    ) -> Dict[str, Any]:
        """Crawl JD HTML from supported company recruiting sites."""
        return mcp_tools.crawl_jobs(
            company=company,
            limit=limit,
            since=since,
            incremental=incremental,
            output_dir=out(output_dir),
            state_path=state_path,
            page_size=page_size,
            max_pages=max_pages,
        )

    @server.tool()
    def parse_jobs(
        output_dir: str = "",
        company: str = "",
        path: str = "",
        overwrite: bool = False,
        model: str = "",
    ) -> Dict[str, Any]:
        """Parse saved JD content.html files into structured parsed.json files with DeepSeek."""
        return mcp_tools.parse_jobs(
            output_dir=out(output_dir),
            company=company,
            path=path,
            overwrite=overwrite,
            model=llm(model),
        )

    @server.tool()
    def list_jobs(
        output_dir: str = "",
        company: str = "",
        category: str = "",
        employment_type: str = "",
        query: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> Dict[str, Any]:
        """List parsed jobs with optional company/category/employment/query filters."""
        return mcp_tools.list_jobs(
            output_dir=out(output_dir),
            company=company,
            category=category,
            employment_type=employment_type,
            query=query,
            page=page,
            page_size=page_size,
        )

    @server.tool()
    def get_job(job_id: str, output_dir: str = "") -> Dict[str, Any]:
        """Return one parsed JD by its JDClaw job id."""
        return mcp_tools.get_job(job_id=job_id, output_dir=out(output_dir))

    @server.tool()
    def analyze_resume_text(text: str, model: str = "") -> Dict[str, Any]:
        """Analyze raw resume text with DeepSeek."""
        return mcp_tools.analyze_resume_text(text=text, model=llm(model))

    @server.tool()
    def analyze_resume_file(
        path: str,
        model: str = "",
        upload_dir: str = "",
        save: bool = True,
    ) -> Dict[str, Any]:
        """Extract and analyze a PDF or DOCX resume file."""
        return mcp_tools.analyze_resume_file(
            path=path,
            model=llm(model),
            upload_dir=uploads(upload_dir),
            save=save,
        )

    @server.tool()
    def match_resume(
        resume_analysis: Optional[Dict[str, Any]] = None,
        resume_path: str = "",
        run_id: str = "",
        output_dir: str = "",
        upload_dir: str = "",
        model: str = "",
        company: str = "",
        category: str = "",
        employment_type: str = "",
        query: str = "",
    ) -> Dict[str, Any]:
        """Match a resume against parsed JDs, optionally filtered by job fields."""
        return mcp_tools.match_resume(
            resume_analysis=resume_analysis,
            resume_path=resume_path,
            run_id=run_id,
            output_dir=out(output_dir),
            upload_dir=uploads(upload_dir),
            model=llm(model),
            company=company,
            category=category,
            employment_type=employment_type,
            query=query,
        )

    @server.tool()
    def tailor_resume_for_jd(
        resume_text: str = "",
        resume_path: str = "",
        resume_analysis: Optional[Dict[str, Any]] = None,
        job_id: str = "",
        job_path: str = "",
        output_dir: str = "",
        model: str = "",
    ) -> Dict[str, Any]:
        """Generate a Markdown tailored resume draft for one JD."""
        return mcp_tools.tailor_resume_for_jd(
            resume_text=resume_text,
            resume_path=resume_path,
            resume_analysis=resume_analysis,
            job_id=job_id,
            job_path=job_path,
            output_dir=out(output_dir),
            model=llm(model),
        )

    return server


def run_mcp(
    *,
    output_dir: str = "output",
    upload_dir: str = "resume_uploads",
    model: str = DEFAULT_DEEPSEEK_MODEL,
) -> None:
    create_mcp(output_dir=output_dir, upload_dir=upload_dir, model=model).run(transport="stdio")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jdclaw-mcp")
    parser.add_argument("--output", default="output", help="output root directory")
    parser.add_argument("--uploads", default="resume_uploads", help="resume upload/report directory")
    parser.add_argument("--model", default=DEFAULT_DEEPSEEK_MODEL, help="DeepSeek model")
    args = parser.parse_args(argv)
    run_mcp(output_dir=args.output, upload_dir=args.uploads, model=args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
