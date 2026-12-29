"""One run of `briefing pick`: gather the week's papers, look closer at the best, choose five."""

import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from briefing.dedupe import arxiv_id
from briefing.models import Item, PaperFacts, PaperPages
from briefing.paper_pages import read_pages
from briefing.pick import Candidate, Pick, Reading, best, build_prompt, check_reading
from briefing.replies import Model, ask_once
from briefing.store import Store

DAYS = 7
CLOSER_LOOK = 25  # how many papers get their pages fetched and their README read
PICKS = 5
_REPOSITORY = re.compile(r"https://github\.com/[\w.-]+/[\w-]+(?:\.[\w-]+)*")
_TEXT_FILES = (".json", ".jsonl", ".yaml", ".yml", ".md", ".txt", ".toml")


def choose(
    store: Store,
    day: date,
    covered: set[str],
    *,
    fetch_arxiv: Callable[[str], str],
    fetch: Callable[[str], str],
    model: Model,
) -> tuple[list[Pick], list[str]]:
    """The best PICKS papers of the DAYS days before `day` and `day` itself, and what went wrong on the way.

    Cut off and started again it goes on: pages are kept for DAYS days, and answers of the model for good.
    """
    problems: list[str] = []
    looked_at = []
    for pick in best(_candidates(store, day, covered), CLOSER_LOOK):
        candidate, name = pick.candidate, pick.candidate.facts.arxiv_id
        try:
            pages = _pages(store, candidate.facts, day, fetch_arxiv, fetch)
        except (OSError, ValueError) as error:
            problems.append(f"{name}: pages not read: {type(error).__name__}")
            looked_at.append(candidate)
            continue
        candidate = replace(candidate, pages=pages)
        if pages.readme:
            try:
                candidate = replace(candidate, reading=_read_readme(store, candidate.item, pages, model))
            except sqlite3.Error:
                raise  # the database failing is not the model failing
            except Exception as error:  # noqa: BLE001 - without the model the other facts still make a choice
                problems.append(f"{name}: the model did not answer: {type(error).__name__}")
        looked_at.append(candidate)
    return best(looked_at, PICKS), problems


def _candidates(store: Store, day: date, covered: set[str]) -> list[Candidate]:
    first = day - timedelta(days=DAYS)
    known = store.papers()
    found: dict[str, Candidate] = {}
    for item in store.all():
        name = arxiv_id(item.url)
        if name is None or name in covered or item.published is None or item.source == "openalex":
            continue
        if not first <= item.published.date() <= day:
            continue
        facts = known.get(name) or _facts_from_abstract(name, item, day)
        # the listing of Hugging Face is preferred, because its row holds the votes
        if name not in found or item.source == "hf":
            found[name] = Candidate(item, facts)
    return list(found.values())


def _facts_from_abstract(name: str, item: Item, day: date) -> PaperFacts:
    repository = _REPOSITORY.search(item.summary)
    listed_on = item.published.date() if item.published else day
    return PaperFacts(name, listed_on, code_url=repository.group() if repository else "")


def _pages(
    store: Store, facts: PaperFacts, day: date, fetch_arxiv: Callable[[str], str], fetch: Callable[[str], str]
) -> PaperPages:
    kept = store.pages(facts.arxiv_id)
    if kept is not None and abs((day - kept.read_on).days) <= DAYS:
        return kept
    pages = read_pages(facts, day, fetch_arxiv=fetch_arxiv, fetch=fetch)
    store.keep_pages(pages)
    return pages


def _read_readme(store: Store, item: Item, pages: PaperPages, model: Model) -> Reading | None:
    return ask_once(
        store, item.id or 0, build_prompt(item, pages), model, lambda reply: check_reading(reply, item, pages)
    )


def covered_ids(paths: Iterable[Path]) -> set[str]:
    """Every arXiv id in the text files at `paths`, folders included: papers that already had their film or post."""
    ids: set[str] = set()
    for path in paths:
        files = [path] if path.is_file() else (file for file in path.rglob("*") if file.suffix in _TEXT_FILES)
        for file in files:
            ids.update(
                re.findall(r"(?<!\d)\d{4}\.\d{5}(?!\d)", file.read_text(encoding="utf-8", errors="replace"))
            )
    return ids
