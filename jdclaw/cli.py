import argparse
import sys

from .adapters import company_names
from .crawler import crawl_company, crawl_incremental, crawl_new_since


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
    return 1
