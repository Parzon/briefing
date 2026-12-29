"""An invented set of sources and a model for tests of a whole day. Nothing here opens a connection."""

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from briefing.arxiv import query_url
from briefing.runner import run

DAY = date(2027, 1, 5)
TOPICS = ["small models", "tutoring"]
FEED = "https://lab.example/feed.xml"
PAPERS = query_url(["cs.CL"], 50)


def paper(number: int, title: str, published: str = "2027-01-04T10:00:00Z") -> str:
    return (
        f"<entry><id>http://arxiv.org/abs/2701.{number:05d}v1</id><published>{published}</published>"
        f"<title>{title}</title><summary>About {title}.</summary></entry>"
    )


def papers(*entries: str) -> str:
    return f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">{"".join(entries)}</feed>'


def feed(title: str, url: str) -> str:
    return (
        f"<rss version='2.0'><channel><item><title>{title}</title><link>{url}</link>"
        "<pubDate>Mon, 04 Jan 2027 09:00:00 +0000</pubDate></item></channel></rss>"
    )


def answer(first: int, second: int, summary: str = "A summary.") -> str:
    return json.dumps(
        {"scores": dict(zip(TOPICS, (first, second), strict=True)), "summary": summary, "reason": "r"}
    )


class World:
    """Sources, a model, and a list of everything they were asked."""

    def __init__(self) -> None:
        self.pages: dict[str, Any] = {
            PAPERS: papers(paper(1, "Alpha"), paper(2, "Beta")),
            FEED: feed("Gamma", "https://lab.example/gamma"),
        }
        self.config: dict[str, Any] = {
            "sources": [
                {"name": "papers", "type": "arxiv", "categories": ["cs.CL"], "max_results": 50},
                {"name": "blogs", "type": "rss", "feeds": [FEED]},
            ],
            "topics": list(TOPICS),
            "weights": {"small models": 2, "tutoring": 1},
            "limits": {"items": 10, "per_source": 3, "days": 7},
        }
        self.fetched: list[str] = []
        self.asked: list[str] = []
        self.replies: dict[str, Any] = {}
        self.model_name: Any = "first model"

    def text(self, url: str) -> str:
        self.fetched.append(url)
        page = self.pages[url]
        if isinstance(page, BaseException):
            raise page
        return page

    def model(self, prompt: str) -> str:
        title = re.search(r"^Title: (.*)$", prompt, re.M)
        assert title is not None
        self.asked.append(title.group(1))
        reply = self.replies.get(title.group(1), answer(5, 5))
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def name(self) -> str:
        if isinstance(self.model_name, BaseException):
            raise self.model_name
        return self.model_name

    def run(self, folder: Path, day: date = DAY, *, force: bool = False) -> dict[str, Any]:
        return run(
            self.config,
            day,
            db_path=folder / "db.sqlite",
            outbox=folder / "outbox",
            fetchers={"text": self.text, "json": self.text},
            model=self.model,
            model_name=self.name,
            force=force,
            sleep=lambda seconds: None,
            clock=lambda: 0.0,
        )


def meta(folder: Path, day: date = DAY) -> dict[str, Any]:
    return json.loads((folder / "outbox" / day.isoformat() / "meta.json").read_text(encoding="utf-8"))
