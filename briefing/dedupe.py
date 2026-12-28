"""Find items that are the same thing reported twice."""
from typing import Optional

from briefing.models import Item

TRACKING_PARAMS = ("ref", "fbclid", "gclid")   # plus every parameter starting with "utm_"


def canonical_url(url: str) -> str:
    """Normalise a URL so two links to the same page compare equal.

    Scheme becomes https; host is lower-cased and loses a leading "www."; the fragment is dropped;
    tracking parameters (TRACKING_PARAMS and anything starting with "utm_") are dropped;
    remaining query parameters are sorted by name; a trailing slash is removed from the path,
    except that an empty path becomes "/". The path keeps its case.

    canonical_url("HTTP://WWW.Example.com/Path/?utm_source=x&b=2&a=1#frag") == "https://example.com/Path?a=1&b=2"
    canonical_url("https://example.com") == "https://example.com/"
    """
    raise NotImplementedError


def arxiv_id(url: str) -> Optional[str]:
    """The arXiv id a URL points to, without version, or None.

    Recognised: arxiv.org/abs/<id>, arxiv.org/pdf/<id> (with or without ".pdf"),
    huggingface.co/papers/<id>. Ids look like "2612.01234" or "hep-th/9901001"; a trailing
    version such as "v3" is removed. Any other host gives None.
    """
    raise NotImplementedError


def normalize_title(title: str) -> str:
    """Lower-case, replace every character that is not a letter or digit with a space,
    collapse runs of spaces, strip.  "Tool-Calling: A  Study!" -> "tool calling a study" """
    raise NotImplementedError


def dedupe(items: list[Item]) -> list[Item]:
    """Remove duplicates, keeping the first occurrence and the original order.

    Two items are the same thing when any of these holds:
      - their canonical_url is equal
      - they point to the same arXiv id (from arxiv_id(url), or external_id when source is "arxiv")
      - their normalize_title is equal AND at least 20 characters long
    The kept item's `points` becomes the highest `points` among its duplicates.
    """
    raise NotImplementedError
