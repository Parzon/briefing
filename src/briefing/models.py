"""The records that travel between the modules."""

from dataclasses import dataclass
from datetime import date, datetime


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


@dataclass(frozen=True)
class Collection:
    """What one source brought on one day."""

    day: date
    source: str
    outcome: int | str | dict[str, int | str]  # as in meta.json: a count, an error, or either per feed
    new_items: int
    is_down: bool  # nothing could be fetched
    is_complete: bool  # nothing failed, so there is no reason to ask again on the same day


@dataclass(frozen=True)
class PaperFacts:
    """What Hugging Face knows about a paper beside its text. Texts are "" when it knows nothing."""

    arxiv_id: str
    listed_on: date
    votes: int = 0
    code_url: str = ""
    code_stars: int = 0
    page_url: str = ""
    media_url: str = ""  # a picture or film that the authors sent along


@dataclass(frozen=True)
class PaperPages:
    """What stands on the pages of a paper and of its code. Texts are "" when nothing was found."""

    arxiv_id: str
    read_on: date
    licence_url: str = ""  # of the paper, as arXiv links it
    code_licence: str = ""  # a short name such as "MIT"
    readme: str = ""
