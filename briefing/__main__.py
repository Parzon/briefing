"""Command line: python3 -m briefing digest ..."""

import argparse
import json
import re
import sys
import time as _time_module
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from briefing import runner as _runner
from briefing.email_render import render_html, render_text
from briefing.pipeline import build_digest
from briefing.store import Store


def _parse_date(value: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}")


def main(argv=None, *, fetchers=None, model=None, sleep=None, clock=None) -> int:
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

    run_parser = subparsers.add_parser("run", help="Run the daily briefing.")
    run_parser.add_argument("--config", required=True)
    run_parser.add_argument("--db", required=True)
    run_parser.add_argument("--outbox", required=True)
    run_parser.add_argument("--date", required=True, type=_parse_date)
    run_parser.add_argument("--force", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "run":
        try:
            config = _runner.load_config(args.config)
        except _runner.ConfigError as exc:
            for problem in exc.problems:
                print(f"config error: {problem}", file=sys.stderr)
            return _runner.EXIT_CONFIG
        result = _runner.run(
            config,
            args.date,
            db_path=args.db,
            outbox=args.outbox,
            fetchers=fetchers if fetchers is not None else _runner.http_fetchers(),
            model=model if model is not None else _runner.http_model(),
            force=args.force,
            sleep=sleep if sleep is not None else _time_module.sleep,
            clock=clock if clock is not None else _time_module.monotonic,
        )
        if result["status"] == "written":
            print(f"written {result['folder']}")
        elif result["status"] == "skipped":
            print(f"skipped {args.date.isoformat()}: already written")
        elif result["status"] == "failed":
            print("failed: every source failed")
        for problem in result["problems"]:
            print(problem, file=sys.stderr)
        return result["exit_code"]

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
