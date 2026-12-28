"""Generic feed parser: RSS 2.0 and Atom, into items."""
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from briefing.models import Item

_ATOM_NS = "http://www.w3.org/2005/Atom"
_TAG_RE = re.compile(r"<[^>]*>")


def clean_text(text) -> str:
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


def _text(element) -> str:
    if element is None:
        return ""
    return "".join(element.itertext())


def _q(tag: str) -> str:
    return f"{{{_ATOM_NS}}}{tag}"


def _parse_rfc822(text: str):
    text = text.strip()
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except (ValueError, TypeError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_iso8601(text: str):
    text = text.strip()
    if not text:
        return None
    try:
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except (ValueError, TypeError, OverflowError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _resolve_url(url: str, feed_url: str) -> str:
    url = url.strip()
    if feed_url:
        return urljoin(feed_url, url)
    return url


def _parse_rss(root, feed_url: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for item_el in root.findall("channel/item"):
        title = clean_text(_text(item_el.find("title")))
        if not title:
            continue

        link_text = _text(item_el.find("link")).strip()
        guid_el = item_el.find("guid")
        guid_text = _text(guid_el).strip() if guid_el is not None else ""
        external_id = guid_text

        url = ""
        if link_text:
            url = link_text
        elif guid_text:
            is_perma = guid_el.get("isPermaLink", "") if guid_el is not None else ""
            if is_perma.strip().lower() != "false":
                url = guid_text
        if not url:
            continue

        url = _resolve_url(url, feed_url)
        if not url or url in seen:
            continue
        seen.add(url)

        summary = clean_text(_text(item_el.find("description")))
        published = _parse_rfc822(_text(item_el.find("pubDate")))

        items.append(
            Item(
                source="rss",
                url=url,
                title=title,
                summary=summary,
                published=published,
                external_id=external_id,
            )
        )
    return items


def _parse_atom(root, feed_url: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for entry in root.findall(_q("entry")):
        title = clean_text(_text(entry.find(_q("title"))))
        if not title:
            continue

        url = ""
        for link_el in entry.findall(_q("link")):
            rel = link_el.get("rel")
            if rel is not None and rel != "alternate":
                continue
            href = (link_el.get("href") or "").strip()
            if href:
                url = href
                break
        if not url:
            continue

        url = _resolve_url(url, feed_url)
        if not url or url in seen:
            continue
        seen.add(url)

        summary = clean_text(_text(entry.find(_q("summary"))))
        if not summary:
            summary = clean_text(_text(entry.find(_q("content"))))

        published_el = entry.find(_q("published"))
        published_text = _text(published_el) if published_el is not None else ""
        if published_text.strip():
            published = _parse_iso8601(published_text)
        else:
            published = _parse_iso8601(_text(entry.find(_q("updated"))))

        external_id = _text(entry.find(_q("id"))).strip()

        items.append(
            Item(
                source="rss",
                url=url,
                title=title,
                summary=summary,
                published=published,
                external_id=external_id,
            )
        )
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
