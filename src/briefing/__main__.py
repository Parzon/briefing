"""Command line: python3 -m briefing digest ..."""

import argparse
import json
import re
import sys
import time as _time_module
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from briefing import runner as _runner
from briefing.email_render import render_html, render_text
from briefing.lock import BusyError, only_one
from briefing.models import Item
from briefing.pipeline import build_digest
from briefing.store import Store


def _parse_date(value: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid date: {value!r}") from exc


def _build_parser() -> argparse.ArgumentParser:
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
    return parser


@dataclass(frozen=True)
class _RunDependencies:
    fetchers: dict[str, Callable[[str], Any]]
    model: Callable[[str], str]
    sleep: Callable[[float], None]
    clock: Callable[[], float]


def _resolve_run_dependencies(
    fetchers: dict[str, Callable[[str], Any]] | None,
    model: Callable[[str], str] | None,
    sleep: Callable[[float], None] | None,
    clock: Callable[[], float] | None,
) -> _RunDependencies:
    return _RunDependencies(
        fetchers=fetchers if fetchers is not None else _runner.http_fetchers(),
        model=model if model is not None else _runner.http_model(),
        sleep=sleep if sleep is not None else _time_module.sleep,
        clock=clock if clock is not None else _time_module.time,
    )


def _print_config_error(exc: _runner.ConfigError) -> None:
    for problem in exc.problems:
        print(f"config error: {problem}", file=sys.stderr)


def _print_run_status(args: argparse.Namespace, result: dict[str, Any]) -> None:
    if result["status"] == "written":
        print(f"written {result['folder']}")
    elif result["status"] == "skipped":
        print(f"skipped {args.date.isoformat()}: already written")
    elif result["status"] == "failed":
        print("failed: every source failed")
    for problem in result["problems"]:
        print(problem, file=sys.stderr)


def _run_command(
    args: argparse.Namespace,
    *,
    fetchers: dict[str, Callable[[str], Any]] | None,
    model: Callable[[str], str] | None,
    sleep: Callable[[float], None] | None,
    clock: Callable[[], float] | None,
) -> int:
    try:
        config = _runner.load_config(args.config)
    except _runner.ConfigError as exc:
        _print_config_error(exc)
        return _runner.EXIT_CONFIG
    dependencies = _resolve_run_dependencies(fetchers, model, sleep, clock)
    try:
        with only_one(Path(f"{args.db}.lock")):
            return _locked_run(args, config, dependencies)
    except BusyError:
        print("busy: another run is going", file=sys.stderr)
        return _runner.EXIT_BUSY


def _locked_run(args: argparse.Namespace, config: dict[str, Any], dependencies: _RunDependencies) -> int:
    result = _runner.run(
        config,
        args.date,
        db_path=args.db,
        outbox=args.outbox,
        fetchers=dependencies.fetchers,
        model=dependencies.model,
        force=args.force,
        sleep=dependencies.sleep,
        clock=dependencies.clock,
    )
    _print_run_status(args, result)
    return result["exit_code"]


def _load_json_file(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _window_bounds(day: date, days: int) -> tuple[datetime, datetime]:
    start = datetime.combine(day - timedelta(days=days - 1), time.min, tzinfo=UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)
    return start, end


def _items_in_window(db_path: str, start: datetime, end: datetime) -> list[Item]:
    store = Store(db_path)
    try:
        items = store.since(start)
    finally:
        store.close()
    return [item for item in items if item.published is not None and item.published < end]


def _write_digest_output(entries: list[dict[str, Any]], day: date, output_format: str) -> None:
    if output_format == "html":
        sys.stdout.write(render_html(entries, day))
    else:
        sys.stdout.write(render_text(entries, day))


def _digest_command(args: argparse.Namespace) -> int:
    if not Path(args.db).exists():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 2
    weights = _load_json_file(args.weights)
    replies = _load_json_file(args.replies)
    start, end = _window_bounds(args.date, args.days)
    items = _items_in_window(args.db, start, end)
    entries = build_digest(items, weights, replies, limit=args.limit)
    _write_digest_output(entries, args.date, args.format)
    return 0


def main(
    argv: list[str] | None = None,
    *,
    fetchers: dict[str, Callable[[str], Any]] | None = None,
    model: Callable[[str], str] | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        return _run_command(args, fetchers=fetchers, model=model, sleep=sleep, clock=clock)
    if args.command != "digest":
        parser.print_usage(sys.stderr)
        return 2
    return _digest_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
