"""Command line: python3 -m briefing digest ..."""

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from briefing.email_render import render_html, render_text
from briefing.pipeline import build_digest
from briefing.store import Store


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="briefing")
    subparsers = parser.add_subparsers(dest="command", required=True)
    digest_parser = subparsers.add_parser("digest", help="Print the digest for a date.")
    digest_parser.add_argument("--db", required=True)
    digest_parser.add_argument("--weights", required=True)
    digest_parser.add_argument("--replies", required=True)
    digest_parser.add_argument("--date", required=True, type=_parse_date)
    digest_parser.add_argument("--days", type=int, default=1)
    digest_parser.add_argument("--limit", type=int, default=10)
    digest_parser.add_argument("--format", choices=("text", "html"), default="text")

    args = parser.parse_args(argv)

    if args.command != "digest":
        parser.print_usage(sys.stderr)
        return 2

    if not Path(args.db).exists():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 2

    with open(args.weights, encoding="utf-8") as handle:
        weights = json.load(handle)
    with open(args.replies, encoding="utf-8") as handle:
        replies = json.load(handle)

    start_date = args.date - timedelta(days=args.days - 1)
    start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end = datetime.combine(args.date + timedelta(days=1), time.min, tzinfo=timezone.utc)

    store = Store(args.db)
    try:
        items = store.since(start)
    finally:
        store.close()
    items = [item for item in items if item.published is not None and item.published < end]

    entries = build_digest(items, weights, replies, limit=args.limit)
    if args.format == "html":
        sys.stdout.write(render_html(entries, args.date))
    else:
        sys.stdout.write(render_text(entries, args.date))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
