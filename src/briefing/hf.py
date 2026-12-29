"""The daily papers of Hugging Face: what people voted for, with the code that belongs to it."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from briefing.models import Item, PaperFacts

API = "https://huggingface.co/api/daily_papers"
_ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}")
_REPOSITORY = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+")


@dataclass(frozen=True)
class Paper:
    """One listed paper: the entry for the digest, and the facts about it that change from day to day."""

    item: Item
    facts: PaperFacts


def papers_url(day: date) -> str:
    """The list of one day, at most 50 papers. The day must be over: a later one is refused by the server."""
    return f"{API}?date={day.isoformat()}&limit=50"


def parse_papers(payload: object) -> list[Paper]:
    """The papers of an answer, in its order. Entries without an arXiv id, a title or a date are left out; an answer
    that is not a list raises ValueError. `published` is the day of the listing, since that is when it is news."""
    if not isinstance(payload, list):
        raise ValueError("the daily papers are not a list")
    papers = []
    for entry in payload:
        paper = _paper(entry.get("paper")) if isinstance(entry, dict) else None
        if paper is not None:
            papers.append(paper)
    return papers


def _paper(data: Any) -> Paper | None:
    if not isinstance(data, dict):
        return None
    arxiv_id, title = str(data.get("id") or ""), _line(data.get("title"))
    listed_at = _moment(data.get("submittedOnDailyAt")) or _moment(data.get("publishedAt"))
    if not _ARXIV_ID.fullmatch(arxiv_id) or not title or listed_at is None:
        return None
    votes = _count(data.get("upvotes"))
    repository = _REPOSITORY.match(str(data.get("githubRepo") or ""))
    media = data.get("mediaUrls")
    item = Item(
        source="hf",
        url=f"https://arxiv.org/abs/{arxiv_id}",
        title=title,
        summary=_line(data.get("summary")),
        published=listed_at,
        external_id=arxiv_id,
        points=votes,
    )
    facts = PaperFacts(
        arxiv_id=arxiv_id,
        listed_on=listed_at.date(),
        votes=votes,
        code_url=repository.group().removesuffix(".git") if repository else "",
        code_stars=_count(data.get("githubStars")),
        page_url=_web_address(data.get("projectPage")),
        media_url=next((url for url in map(_web_address, media) if url), "")
        if isinstance(media, list)
        else "",
    )
    return Paper(item, facts)


def _line(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _web_address(value: object) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"https://\S+", value) else ""


def _moment(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
