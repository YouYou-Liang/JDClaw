import argparse
import sys

from .adapters import company_names
from .crawler import crawl_company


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
    crawl_parser.add_argument("--limit", "-m", type=int, required=True, help="max JD count")
    crawl_parser.add_argument("--output", default="output", help="output root directory")

    args = parser.parse_args(argv)
    if args.command == "crawl":
        results = crawl_company(args.company, args.limit, args.output)
        ok_count = 0
        for result in results:
            if result.ok:
                ok_count += 1
                print(f"OK {result.company} {result.job_id} {result.output_path}")
            else:
                print(f"ERR {result.company} {result.job_id} {result.error}", file=sys.stderr)
        return 0 if ok_count == len(results) else 1
    return 1
