import argparse
import sys

from .adapters import company_names
from .crawler import crawl_company, crawl_incremental, crawl_new_since
from .deepseek import DEFAULT_DEEPSEEK_MODEL
from .parser import parse_job_path, parse_output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jdclaw")
    subparsers = parser.add_subparsers(dest="command", required=True)

    crawl_parser = subparsers.add_parser("crawl", help="crawl JD HTML")
    crawl_parser.add_argument(
        "--company",
        required=True,
        choices=["all", *company_names()],
        help="company adapter to run",
    )
    crawl_parser.add_argument("--limit", "-m", type=int, help="max JD count")
    crawl_parser.add_argument("--output", default="output", help="output root directory")
    crawl_parser.add_argument(
        "--since",
        help="crawl new jobs on or after YYYY-MM-DD; uses local state to avoid duplicates",
    )
    crawl_parser.add_argument(
        "--incremental",
        action="store_true",
        help="crawl jobs not already present in output/state, without requiring post dates",
    )
    crawl_parser.add_argument(
        "--state",
        help="state file for duplicate detection; defaults to <output>/.jdclaw_state.json",
    )
    crawl_parser.add_argument("--page-size", type=int, default=20, help="page size for paged crawls")
    crawl_parser.add_argument("--max-pages", type=int, default=50, help="max pages for paged crawls")

    parse_parser = subparsers.add_parser("parse", help="parse saved JD HTML with DeepSeek")
    parse_parser.add_argument("--output", default="output", help="output root directory")
    parse_parser.add_argument(
        "--company",
        choices=company_names(),
        help="only parse one company directory under output",
    )
    parse_parser.add_argument(
        "--path",
        help="parse one JD directory or content.html file instead of scanning output",
    )
    parse_parser.add_argument(
        "--overwrite",
        action="store_true",
        help="re-parse even when parsed.json already exists",
    )
    parse_parser.add_argument(
        "--model",
        default=DEFAULT_DEEPSEEK_MODEL,
        help=f"DeepSeek model to use, default: {DEFAULT_DEEPSEEK_MODEL}",
    )

    web_parser = subparsers.add_parser("web", help="run the local JDClaw web UI")
    web_parser.add_argument("--output", default="output", help="output root directory")
    web_parser.add_argument(
        "--uploads",
        default="resume_uploads",
        help="directory for uploaded resumes and match reports",
    )
    web_parser.add_argument(
        "--model",
        default=DEFAULT_DEEPSEEK_MODEL,
        help=f"DeepSeek model to use, default: {DEFAULT_DEEPSEEK_MODEL}",
    )
    web_parser.add_argument("--host", default="127.0.0.1", help="host to bind")
    web_parser.add_argument("--port", type=int, default=5000, help="port to bind")
    web_parser.add_argument("--debug", action="store_true", help="enable Flask debug mode")


    mcp_parser = subparsers.add_parser("mcp", help="run the JDClaw MCP server over stdio")
    mcp_parser.add_argument("--output", default="output", help="output root directory")
    mcp_parser.add_argument(
        "--uploads",
        default="resume_uploads",
        help="directory for uploaded resumes and match reports",
    )
    mcp_parser.add_argument(
        "--model",
        default=DEFAULT_DEEPSEEK_MODEL,
        help=f"DeepSeek model to use, default: {DEFAULT_DEEPSEEK_MODEL}",
    )

    agent_parser = subparsers.add_parser("agent", help="chat with a DeepSeek-backed JDClaw agent")
    agent_parser.add_argument("--output", default="output", help="output root directory")
    agent_parser.add_argument(
        "--uploads",
        default="resume_uploads",
        help="directory for uploaded resumes and match reports",
    )
    agent_parser.add_argument(
        "--model",
        default=DEFAULT_DEEPSEEK_MODEL,
        help=f"DeepSeek model to use, default: {DEFAULT_DEEPSEEK_MODEL}",
    )

    args = parser.parse_args(argv)
    if args.command == "crawl":
        if args.incremental and args.since:
            crawl_parser.error("--incremental cannot be used with --since")
        if args.incremental:
            results = crawl_incremental(
                args.company,
                args.output,
                state_path=args.state,
                page_size=args.page_size,
                max_pages=args.max_pages,
                limit=args.limit,
            )
        elif args.since:
            results = crawl_new_since(
                args.company,
                args.since,
                args.output,
                state_path=args.state,
                page_size=args.page_size,
                max_pages=args.max_pages,
            )
        else:
            if args.limit is None:
                crawl_parser.error("--limit is required unless --since or --incremental is provided")
            results = crawl_company(args.company, args.limit, args.output)
        ok_count = 0
        for result in results:
            if result.ok:
                ok_count += 1
                print(f"OK {result.company} {result.job_id} {result.output_path}")
            else:
                print(f"ERR {result.company} {result.job_id} {result.error}", file=sys.stderr)
        if not results:
            print("NOOP no new jobs")
        return 0 if ok_count == len(results) else 1
    if args.command == "parse":
        if args.path and args.company:
            parse_parser.error("--path cannot be used with --company")
        if args.path:
            results = [parse_job_path(args.path, overwrite=args.overwrite, model=args.model)]
        else:
            results = parse_output(
                args.output,
                company=args.company,
                overwrite=args.overwrite,
                model=args.model,
            )
        ok_count = 0
        for result in results:
            if result.ok:
                ok_count += 1
                status = "SKIP" if result.skipped else "OK"
                print(f"{status} parsed {result.output_path}")
            else:
                print(f"ERR parsed {result.input_path} {result.error}", file=sys.stderr)
        if not results:
            print("NOOP no JD HTML found")
        return 0 if ok_count == len(results) else 1
    if args.command == "web":
        from .webapp import run_web

        run_web(
            output_dir=args.output,
            upload_dir=args.uploads,
            model=args.model,
            host=args.host,
            port=args.port,
            debug=args.debug,
        )
        return 0
    if args.command == "mcp":
        from .mcp_server import run_mcp

        run_mcp(output_dir=args.output, upload_dir=args.uploads, model=args.model)
        return 0
    if args.command == "agent":
        from .agent import main as agent_main

        return agent_main(["--output", args.output, "--uploads", args.uploads, "--model", args.model])
    return 1
