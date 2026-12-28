"""Generic feed parser: RSS 2.0 and Atom, into items."""
from briefing.models import Item


def clean_text(text) -> str:
    """Make feed text plain: replace every HTML tag (anything from "<" to the next ">") with one
    space, then turn HTML entities into characters (html.unescape), then collapse every run of
    whitespace to one space and strip. None gives "".

    clean_text("<p>Hello   <i>world</i>.</p><p>Second &amp; more.</p>") == "Hello world . Second & more."
    """
    raise NotImplementedError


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
    raise NotImplementedError
