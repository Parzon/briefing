"""Generic feed parser: RSS 2.0 and Atom, into items."""

import html
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from briefing.models import Item

_ATOM_NS = "http://www.w3.org/2005/Atom"
_TAG_RE = re.compile(r"<[^>]*>")


def clean_text(text: str | None) -> str:
    """Make feed text plain: replace every HTML tag (anything from "<" to the next ">") with one
    space, then turn HTML entities into characters (html.unescape), then collapse every run of
    whitespace to one space and strip. None gives "".

    clean_text("<p>Hello   <i>world</i>.</p><p>Second &amp; more.</p>") == "Hello world . Second & more."
    """
    if text is None:
        return ""
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return " ".join(text.split())


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return "".join(element.itertext())


def _q(tag: str) -> str:
    return f"{{{_ATOM_NS}}}{tag}"


def _to_utc(parsed: datetime) -> datetime:
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_rfc822(text: str) -> datetime | None:
    text = text.strip()
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except (ValueError, TypeError, OverflowError):
        return None
    return _to_utc(parsed)


def _parse_iso8601(text: str) -> datetime | None:
    text = text.strip()
    if not text:
        return None
    try:
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except (ValueError, TypeError, OverflowError):
        return None
    return _to_utc(parsed)


def _resolve_url(url: str, feed_url: str) -> str:
    url = url.strip()
    if feed_url:
        return urljoin(feed_url, url)
    return url


def _claim_url(url: str, feed_url: str, seen: set[str]) -> str | None:
    resolved = _resolve_url(url, feed_url)
    if not resolved or resolved in seen:
        return None
    seen.add(resolved)
    return resolved


def _guid_text(guid_el: ET.Element | None) -> str:
    return _text(guid_el).strip()


def _guid_is_perma_link(guid_el: ET.Element | None) -> bool:
    is_perma = guid_el.get("isPermaLink", "") if guid_el is not None else ""
    return is_perma.strip().lower() != "false"


def _rss_url_and_id(item_el: ET.Element) -> tuple[str, str]:
    link_text = _text(item_el.find("link")).strip()
    guid_el = item_el.find("guid")
    external_id = _guid_text(guid_el)
    if link_text:
        return link_text, external_id
    if external_id and _guid_is_perma_link(guid_el):
        return external_id, external_id
    return "", external_id


def _rss_item(item_el: ET.Element, feed_url: str, seen: set[str]) -> Item | None:
    title = clean_text(_text(item_el.find("title")))
    if not title:
        return None
    url, external_id = _rss_url_and_id(item_el)
    if not url:
        return None
    resolved_url = _claim_url(url, feed_url, seen)
    if resolved_url is None:
        return None
    return Item(
        source="rss",
        url=resolved_url,
        title=title,
        summary=clean_text(_text(item_el.find("description"))),
        published=_parse_rfc822(_text(item_el.find("pubDate"))),
        external_id=external_id,
    )


def _parse_rss(root: ET.Element, feed_url: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for item_el in root.findall("channel/item"):
        item = _rss_item(item_el, feed_url, seen)
        if item is not None:
            items.append(item)
    return items


def _atom_url(entry: ET.Element) -> str:
    for link_el in entry.findall(_q("link")):
        rel = link_el.get("rel")
        if rel is not None and rel != "alternate":
            continue
        href = (link_el.get("href") or "").strip()
        if href:
            return href
    return ""


def _atom_summary(entry: ET.Element) -> str:
    summary = clean_text(_text(entry.find(_q("summary"))))
    if summary:
        return summary
    return clean_text(_text(entry.find(_q("content"))))


def _atom_published(entry: ET.Element) -> datetime | None:
    published_text = _text(entry.find(_q("published")))
    if published_text.strip():
        return _parse_iso8601(published_text)
    return _parse_iso8601(_text(entry.find(_q("updated"))))


def _atom_item(entry: ET.Element, feed_url: str, seen: set[str]) -> Item | None:
    title = clean_text(_text(entry.find(_q("title"))))
    if not title:
        return None
    url = _atom_url(entry)
    if not url:
        return None
    resolved_url = _claim_url(url, feed_url, seen)
    if resolved_url is None:
        return None
    return Item(
        source="rss",
        url=resolved_url,
        title=title,
        summary=_atom_summary(entry),
        published=_atom_published(entry),
        external_id=_text(entry.find(_q("id"))).strip(),
    )


def _parse_atom(root: ET.Element, feed_url: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for entry in root.findall(_q("entry")):
        item = _atom_item(entry, feed_url, seen)
        if item is not None:
            items.append(item)
    return items


def parse(xml_text: str, feed_url: str = "") -> list[Item]:
    """Parse an RSS 2.0 or Atom document into items, in document order. `source` is always "rss".

    Text that is not well-formed XML raises ValueError. A well-formed document that is neither
    (root element is not <rss> and not Atom's <feed>) gives [].

    RSS 2.0 (<rss><channel><item>):
      - title from <title>, summary from <description>, both through clean_text
      - url from <link>; if <link> is missing or empty, use <guid> unless its isPermaLink
        attribute is "false" (compare case-insensitively); with no usable link the item is skipped
      - external_id is the <guid> text, or "" when there is none
      - published from <pubDate> (RFC 822, e.g. "Mon, 28 Dec 2026 06:30:00 +0530"), converted to UTC;
        a missing or unreadable date gives None

    Atom (<feed xmlns="http://www.w3.org/2005/Atom"><entry>):
      - title from <title>; summary from <summary>, or from <content> when <summary> is missing
        or blank; both through clean_text
      - url is the href of the first <link> whose rel is "alternate" or which has no rel;
        with no such link the entry is skipped
      - external_id is the <id> text, or ""
      - published from <published>, or <updated> when there is no <published> (ISO 8601 with "Z"
        or an offset), converted to UTC; unreadable gives None

    Both: surrounding whitespace in urls is stripped; when `feed_url` is given, urls are resolved
    against it (urllib.parse.urljoin), otherwise left as written; entries whose title is empty
    after clean_text are skipped; if two entries have the same final url, only the first is kept.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"malformed XML: {exc}") from exc

    if root.tag == "rss":
        return _parse_rss(root, feed_url)
    if root.tag == _q("feed"):
        return _parse_atom(root, feed_url)
    return []
