"""arXiv: build the query URL and parse the Atom feed the API returns."""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from briefing.models import Item

API = "http://export.arxiv.org/api/query"
_NS = "http://www.w3.org/2005/Atom"


def _q(tag: str) -> str:
    return f"{{{_NS}}}{tag}"


def _text(element) -> str:
    if element is None:
        return ""
    return "".join(element.itertext())


def _collapse(element) -> str:
    return " ".join(_text(element).split())


def query_url(categories: list[str], max_results: int = 50) -> str:
    """URL for the newest submissions in the given categories.

    query_url(["cs.CL", "cs.LG"], 25) ==
    "http://export.arxiv.org/api/query?search_query=cat:cs.CL+OR+cat:cs.LG&sortBy=submittedDate&sortOrder=descending&max_results=25"

    An empty category list raises ValueError.
    """
    if not categories:
        raise ValueError("at least one category is required")
    search_query = "+OR+".join(f"cat:{category}" for category in categories)
    return (
        f"{API}?search_query={search_query}"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={max_results}"
    )


def parse_feed(xml_text: str) -> list[Item]:
    """Parse an arXiv API Atom feed into items, in feed order.

    For each <entry>:
      - source is "arxiv"
      - external_id is the arXiv id without its version: "2612.01234", or "hep-th/9901001" for old ids
      - url is "https://arxiv.org/abs/<external_id>"
      - title and summary have every run of whitespace collapsed to one space, and are stripped
      - published is a timezone-aware UTC datetime from <published>, or None if absent
    Entries without an <id> are skipped. Text that is not well-formed XML raises ValueError.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"malformed XML: {exc}") from exc

    items: list[Item] = []
    for entry in root.findall(_q("entry")):
        id_text = _text(entry.find(_q("id"))).strip()
        if not id_text:
            continue
        if "/abs/" in id_text:
            external_id = id_text.rsplit("/abs/", 1)[-1]
        else:
            external_id = id_text
        external_id = re.sub(r"v\d+$", "", external_id).strip()

        published_element = entry.find(_q("published"))
        published = None
        if published_element is not None:
            published_text = _text(published_element).strip()
            if published_text:
                parsed = datetime.fromisoformat(
                    published_text.replace("Z", "+00:00")
                    if published_text.endswith("Z")
                    else published_text
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                published = parsed.astimezone(timezone.utc)

        tags: list[str] = []
        for category in entry.findall(_q("category")):
            term = category.get("term")
            if term and term not in tags:
                tags.append(term)

        items.append(
            Item(
                source="arxiv",
                url=f"https://arxiv.org/abs/{external_id}",
                title=_collapse(entry.find(_q("title"))),
                summary=_collapse(entry.find(_q("summary"))),
                published=published,
                external_id=external_id,
                tags=tuple(tags),
            )
        )
    return items
