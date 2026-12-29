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

from briefing import agent, compare, pick, picking, reader, scorecard
from briefing import runner as _runner
from briefing.collect import fetch_politely
from briefing.edition import make_edition
from briefing.email_render import render_html, render_text
from briefing.lock import BusyError, only_one
from briefing.models import Item
from briefing.outbox import add_file
from briefing.pipeline import build_digest
from briefing.ratelimit import SharedRateLimiter
from briefing.replies import Model, ask_once, name_of
from briefing.store import Store
from briefing.web import ModelServer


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

    scorecard_parser = subparsers.add_parser(
        "scorecard", help="How many picks of a week were wanted, from the votes."
    )
    scorecard_parser.add_argument("--db", required=True)
    scorecard_parser.add_argument("--outbox", required=True)
    scorecard_parser.add_argument("--date", required=True, type=_parse_date, help="Any day of the week.")

    compare_parser = subparsers.add_parser("compare", help="Model against keywords on labelled entries.")
    compare_parser.add_argument("--config", required=True)
    compare_parser.add_argument("--db", required=True)
    compare_parser.add_argument("--labels", required=True)
    compare_parser.add_argument("--interests", required=True)

    pick_parser = subparsers.add_parser("pick", help="The papers of the week that suit a film or a post.")
    pick_parser.add_argument("--db", required=True)
    pick_parser.add_argument("--date", required=True, type=_parse_date)
    pick_parser.add_argument("--json", help="Write the picks with all fields to this file.")
    pick_parser.add_argument(
        "--covered",
        action="append",
        default=[],
        help="A file or folder that names papers already used. Repeatable.",
    )

    agent_parser = subparsers.add_parser(
        "agent", help="Answer one request of the orchestrator from standard input."
    )
    agent_parser.add_argument("--db", required=True)
    agent_parser.add_argument("--outbox", required=True)
    agent_parser.add_argument("--date", type=_parse_date, help="Take this day for today.")
    return parser


@dataclass(frozen=True)
class _RunDependencies:
    fetchers: dict[str, Callable[[str], Any]]
    model: Model
    sleep: Callable[[float], None]
    clock: Callable[[], float]


def _named_model(answer: Callable[[str], str] | None) -> Model:
    if answer is not None:
        return Model(answer, lambda: "given")
    server = ModelServer()
    return Model(server.answer, server.name)


def _resolve_run_dependencies(
    fetchers: dict[str, Callable[[str], Any]] | None,
    model: Callable[[str], str] | None,
    sleep: Callable[[float], None] | None,
    clock: Callable[[], float] | None,
) -> _RunDependencies:
    return _RunDependencies(
        fetchers=fetchers if fetchers is not None else _runner.http_fetchers(),
        model=_named_model(model),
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
        model=dependencies.model.answer,
        model_name=dependencies.model.name,
        force=args.force,
        sleep=dependencies.sleep,
        clock=dependencies.clock,
    )
    _print_run_status(args, result)
    if "speech" not in config or result["folder"] is None:
        return result["exit_code"]
    return _speak(args, config, dependencies.model, result)


def _speak(args: argparse.Namespace, config: dict[str, Any], model: Model, result: dict[str, Any]) -> int:
    store = Store(args.db)
    try:
        edition = make_edition(Path(result["folder"]), args.date, store, model, config["speech"]["command"])
    finally:
        store.close()
    for line in edition.done:
        print(line)
    for problem in edition.problems:
        print(problem, file=sys.stderr)
    return _runner.EXIT_PARTIAL if edition.problems else result["exit_code"]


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


def _scorecard_command(args: argparse.Namespace) -> int:
    if not Path(args.db).exists():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 2
    monday = args.date - timedelta(days=args.date.weekday())
    days, shown = scorecard.shown_in_week(Path(args.outbox), monday)
    store = Store(args.db)
    try:
        votes = store.vote_counts_by_entry()
    finally:
        store.close()
    print(scorecard.render(scorecard.score_week(monday, days, shown, votes)), end="")
    return 0


def _compare_command(args: argparse.Namespace, model: Model) -> int:
    """Ask the model about every labelled entry it has not judged yet, then compare. Cut off, it goes on from there."""
    config = _runner.load_config(args.config)
    labels = compare.read_labels(Path(args.labels))
    topics = config["topics"]
    store = Store(args.db)

    def ask(item: Item) -> dict[str, int] | None:
        prompt = reader.build_prompt(item, topics)
        reply = ask_once(store, item.id or 0, prompt, model, lambda text: reader.parse_reply(text, topics))
        return None if reply is None else reply["scores"]

    try:
        text = compare.compare(
            store.all(),
            labels,
            interests_text=Path(args.interests).read_text(encoding="utf-8"),
            weights=config["weights"],
            per_source=config["limits"]["per_source"],
            ask=ask,
        )
    finally:
        store.close()
    print(text, end="")
    return 0


def _pick_command(
    args: argparse.Namespace,
    fetch: Callable[[str], str],
    model: Model,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if not Path(args.db).exists():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 2
    paths = [Path(path).expanduser() for path in args.covered]
    if absent := [str(path) for path in paths if not path.exists()]:
        print(f"error: not found: {', '.join(absent)}", file=sys.stderr)
        return 2
    store = Store(args.db)
    try:
        limiter = SharedRateLimiter(store, "arxiv", _runner.ARXIV_INTERVAL, clock=clock, sleep=sleep)
        picks, problems = picking.choose(
            store,
            args.date,
            picking.covered_ids(paths),
            fetch_arxiv=lambda url: fetch_politely(url, fetch, limiter, sleep),
            fetch=fetch,
            model=model,
        )
    finally:
        store.close()
    if args.json:
        add_file(Path(args.json), pick.as_json(picks, args.date.isoformat(), name_of(model)))
    print(pick.as_text(picks), end="")
    for problem in problems:
        print(problem, file=sys.stderr)
    return _runner.EXIT_PARTIAL if problems else 0


def _agent_command(args: argparse.Namespace) -> int:
    today = args.date if args.date is not None else datetime.now().astimezone().date()
    store = Store(args.db) if Path(args.db).exists() else None
    try:
        answer = agent.answer(sys.stdin.read(), Path(args.outbox), store, today)
    except agent.RequestError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()
    print(answer.as_line(), flush=True)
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
    if args.command == "scorecard":
        return _scorecard_command(args)
    if args.command == "pick":
        needs = _resolve_run_dependencies(fetchers, model, sleep, clock)
        return _pick_command(args, needs.fetchers["text"], needs.model, needs.sleep, needs.clock)
    if args.command == "agent":
        return _agent_command(args)
    if args.command == "compare":
        return _compare_command(args, _named_model(model))
    return _digest_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
