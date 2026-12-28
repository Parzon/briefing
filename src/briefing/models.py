from dataclasses import dataclass
from datetime import datetime


@dataclass
class Item:
    """One thing the briefing might show: a paper, a post, a release."""

    source: str  # "arxiv", "hn", "rss", ...
    url: str
    title: str
    summary: str = ""
    published: datetime | None = None  # timezone-aware UTC, or None when unknown
    external_id: str = ""  # arXiv id, Hacker News id, ...
    points: int = 0  # popularity signal, e.g. Hacker News points
    id: int | None = None  # row id, set by the store
    tags: tuple = ()
