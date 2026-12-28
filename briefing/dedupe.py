"""Find items that are the same thing reported twice."""
import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse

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
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host and parsed.netloc:
        host = parsed.netloc.rsplit("@", 1)[-1].split(":")[0].lower()
    if host.startswith("www."):
        host = host[4:]
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = host
    if port:
        netloc = f"{host}:{port}"
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    filtered = [
        (name, value)
        for name, value in pairs
        if name not in TRACKING_PARAMS and not name.startswith("utm_")
    ]
    filtered.sort(key=lambda pair: pair[0])
    query = urlencode(filtered)
    result = f"https://{netloc}{path}"
    if query:
        result = f"{result}?{query}"
    return result


def arxiv_id(url: str) -> Optional[str]:
    """The arXiv id a URL points to, without version, or None.

    Recognised: arxiv.org/abs/<id>, arxiv.org/pdf/<id> (with or without ".pdf"),
    huggingface.co/papers/<id>. Ids look like "2612.01234" or "hep-th/9901001"; a trailing
    version such as "v3" is removed. Any other host gives None.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or ""
    remainder: Optional[str] = None
    is_pdf = False
    if host == "arxiv.org" and path.startswith("/abs/"):
        remainder = path[len("/abs/"):]
    elif host == "arxiv.org" and path.startswith("/pdf/"):
        remainder = path[len("/pdf/"):]
        is_pdf = True
    elif host == "huggingface.co" and path.startswith("/papers/"):
        remainder = path[len("/papers/"):]
    else:
        return None
    if not remainder:
        return None
    remainder = remainder.rstrip("/")
    if not remainder:
        return None
    if is_pdf and remainder.endswith(".pdf"):
        remainder = remainder[:-4]
    match = re.fullmatch(r"(\d{4}\.\d{4,5})(?:v\d+)?", remainder)
    if match:
        return match.group(1)
    match = re.fullmatch(
        r"([A-Za-z][A-Za-z\-]*(?:\.[A-Za-z]+)?/\d{7})(?:v\d+)?", remainder
    )
    if match:
        return match.group(1)
    return None


def normalize_title(title: str) -> str:
    """Lower-case, replace every character that is not a letter or digit with a space,
    collapse runs of spaces, strip.  "Tool-Calling: A  Study!" -> "tool calling a study" """
    spaced = "".join(ch if ch.isalnum() else " " for ch in title.lower())
    return re.sub(r"\s+", " ", spaced).strip()


def _arxiv_keys(item: Item) -> set:
    keys = set()
    aid = arxiv_id(item.url)
    if aid:
        keys.add(aid)
    if item.source == "arxiv" and item.external_id:
        cleaned = item.external_id.strip()
        if cleaned.endswith(".pdf"):
            cleaned = cleaned[:-4]
        cleaned = re.sub(r"v\d+$", "", cleaned)
        if cleaned:
            keys.add(cleaned)
    return keys


def dedupe(items: list[Item]) -> list[Item]:
    """Remove duplicates, keeping the first occurrence and the original order.

    Two items are the same thing when any of these holds:
      - their canonical_url is equal
      - they point to the same arXiv id (from arxiv_id(url), or external_id when source is "arxiv")
      - their normalize_title is equal AND at least 20 characters long
    The kept item's `points` becomes the highest `points` among its duplicates.
    """
    if not items:
        return []
    canonicals = [canonical_url(item.url) for item in items]
    arxiv_keys = [_arxiv_keys(item) for item in items]
    titles = [normalize_title(item.title) for item in items]

    def is_duplicate(i: int, j: int) -> bool:
        if canonicals[i] == canonicals[j]:
            return True
        if arxiv_keys[i] & arxiv_keys[j]:
            return True
        if titles[i] == titles[j] and len(titles[i]) >= 20:
            return True
        return False

    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if is_duplicate(i, j):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri

    result: list[Item] = []
    kept_by_root = {}
    for index, item in enumerate(items):
        root = find(index)
        if root not in kept_by_root:
            kept_by_root[root] = item
            result.append(item)
        elif item.points > kept_by_root[root].points:
            kept_by_root[root].points = item.points
    return result
