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
from briefing.pick import Candidate, Pick, Reading, build_prompt, check_reading, most_possible, score
from briefing.replies import Model, ask_once
from briefing.store import Store

DAYS = 7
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

    Looking closer costs a slow request or a question to the model, so it is done as seldom as possible: always for the
    paper that can still reach most, one step at a time. When that paper has no open question left, no other can beat
    it, and it is the next pick. Cut off and started again it goes on: pages are kept for DAYS days, and answers of the
    model for good.
    """
    problems: list[str] = []
    picks: list[Pick] = []
    waiting = _candidates(store, day, covered)
    finished: set[str] = set()

    def reach(candidate: Candidate) -> tuple[float, int, str]:
        is_finished = candidate.facts.arxiv_id in finished
        points = score(candidate).score if is_finished else most_possible(candidate)
        return points, candidate.facts.votes, candidate.facts.arxiv_id

    while waiting and len(picks) < PICKS:
        candidate = max(waiting, key=reach)
        waiting.remove(candidate)
        name = candidate.facts.arxiv_id
        if name in finished:
            picks.append(score(candidate))
            continue
        try:
            if candidate.pages is None:
                candidate = replace(candidate, pages=_pages(store, candidate.facts, day, fetch_arxiv, fetch))
            else:
                candidate = replace(candidate, reading=_read_readme(store, candidate, model))
                finished.add(name)
        except sqlite3.Error:
            raise  # the database failing is not a paper failing
        except Exception as error:  # noqa: BLE001 - one paper that cannot be looked at must not stop the others
            problems.append(f"{name}: not looked at in full: {type(error).__name__}")
            finished.add(name)
        waiting.append(candidate)
    return picks, problems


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


def _read_readme(store: Store, candidate: Candidate, model: Model) -> Reading | None:
    item, pages = candidate.item, candidate.pages
    if pages is None or not pages.readme:
        return None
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
