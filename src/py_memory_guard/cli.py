"""CLI entry point for py-memory-guard."""
from __future__ import annotations

import argparse
import json
import sys

from .guard import status_snapshot
from .patterns import scan_uncached_builds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="py-memory-guard",
        description="Runtime memory snapshot & static leak-regression scanner.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("snapshot", help="Print current process RSS & system memory snapshot as JSON")

    p_scan = sub.add_parser(
        "scan",
        help="Scan Python files for direct uncached googleapiclient.discovery.build() calls",
    )
    p_scan.add_argument("path", help="Directory or file to scan")
    p_scan.add_argument(
        "--allow-file",
        action="append",
        default=[],
        help="Basename of file allowed to call build() (may be repeated)",
    )

    args = parser.parse_args(argv)

    if args.command == "snapshot":
        print(json.dumps(status_snapshot(), indent=2))
        return 0

    if args.command == "scan":
        findings = scan_uncached_builds(args.path, allow_files=args.allow_file)
        if not findings:
            print("OK: no uncached build() calls found.")
            return 0
        for item in findings:
            print(f"{item.path}:{item.line}: {item.snippet}")
        return 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
