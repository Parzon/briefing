"""Find items that are the same thing reported twice."""

import re
from dataclasses import dataclass
from urllib.parse import ParseResult, parse_qsl, urlencode, urlparse

from briefing.models import Item

TRACKING_PARAMS = ("ref", "fbclid", "gclid")  # plus every parameter starting with "utm_"


def _strip_www(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def _host_from_parsed(parsed: ParseResult) -> str:
    host = (parsed.hostname or "").lower()
    if not host and parsed.netloc:
        host = parsed.netloc.rsplit("@", 1)[-1].split(":")[0].lower()
    return _strip_www(host)


def _netloc_from_parsed(parsed: ParseResult) -> str:
    host = _host_from_parsed(parsed)
    try:
        port = parsed.port
    except ValueError:
        port = None
    return f"{host}:{port}" if port else host


def _normalized_path(path: str) -> str:
    if not path or path == "/":
        return "/"
    return path.rstrip("/") or "/"


def _is_tracking_param(name: str) -> bool:
    return name in TRACKING_PARAMS or name.startswith("utm_")


def _sorted_query_pairs(query: str) -> list[tuple[str, str]]:
    pairs = [
        (name, value)
        for name, value in parse_qsl(query, keep_blank_values=True)
        if not _is_tracking_param(name)
    ]
    pairs.sort(key=lambda pair: pair[0])
    return pairs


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
    result = f"https://{_netloc_from_parsed(parsed)}{_normalized_path(parsed.path)}"
    query = urlencode(_sorted_query_pairs(parsed.query))
    return f"{result}?{query}" if query else result


def _arxiv_remainder(host: str, path: str) -> tuple[str, bool] | None:
    """The part after a recognised arXiv route, plus whether it is a pdf route."""
    if host == "arxiv.org" and path.startswith("/abs/"):
        return path[len("/abs/") :], False
    if host == "arxiv.org" and path.startswith("/pdf/"):
        return path[len("/pdf/") :], True
    if host == "huggingface.co" and path.startswith("/papers/"):
        return path[len("/papers/") :], False
    return None


def _clean_arxiv_remainder(remainder: str, is_pdf: bool) -> str | None:
    remainder = remainder.rstrip("/")
    if not remainder:
        return None
    if is_pdf and remainder.endswith(".pdf"):
        remainder = remainder[:-4]
    return remainder or None


def _match_arxiv_id(remainder: str) -> str | None:
    match = re.fullmatch(r"(\d{4}\.\d{4,5})(?:v\d+)?", remainder)
    if match:
        return match.group(1)
    match = re.fullmatch(r"([A-Za-z][A-Za-z\-]*(?:\.[A-Za-z]+)?/\d{7})(?:v\d+)?", remainder)
    return match.group(1) if match else None


def arxiv_id(url: str) -> str | None:
    """The arXiv id a URL points to, without version, or None.

    Recognised: arxiv.org/abs/<id>, arxiv.org/pdf/<id> (with or without ".pdf"),
    huggingface.co/papers/<id>. Ids look like "2612.01234" or "hep-th/9901001"; a trailing
    version such as "v3" is removed. Any other host gives None.
    """
    parsed = urlparse(url)
    host = _strip_www((parsed.hostname or "").lower())
    extracted = _arxiv_remainder(host, parsed.path or "")
    if extracted is None:
        return None
    remainder, is_pdf = extracted
    cleaned = _clean_arxiv_remainder(remainder, is_pdf)
    if cleaned is None:
        return None
    return _match_arxiv_id(cleaned)


def normalize_title(title: str) -> str:
    """Lower-case, replace every character that is not a letter or digit with a space,
    collapse runs of spaces, strip.  "Tool-Calling: A  Study!" -> "tool calling a study" """
    spaced = "".join(ch if ch.isalnum() else " " for ch in title.lower())
    return re.sub(r"\s+", " ", spaced).strip()


def _clean_external_arxiv_id(external_id: str) -> str:
    cleaned = external_id.strip()
    if cleaned.endswith(".pdf"):
        cleaned = cleaned[:-4]
    return re.sub(r"v\d+$", "", cleaned)


def _arxiv_keys(item: Item) -> set[str]:
    keys: set[str] = set()
    aid = arxiv_id(item.url)
    if aid:
        keys.add(aid)
    if item.source == "arxiv" and item.external_id:
        cleaned = _clean_external_arxiv_id(item.external_id)
        if cleaned:
            keys.add(cleaned)
    return keys


@dataclass(frozen=True)
class _Fingerprint:
    canonical: str
    arxiv_keys: frozenset[str]
    normalized_title: str


def _fingerprint(item: Item) -> _Fingerprint:
    return _Fingerprint(
        canonical=canonical_url(item.url),
        arxiv_keys=frozenset(_arxiv_keys(item)),
        normalized_title=normalize_title(item.title),
    )


def _is_duplicate(first: _Fingerprint, second: _Fingerprint) -> bool:
    if first.canonical == second.canonical:
        return True
    if first.arxiv_keys & second.arxiv_keys:
        return True
    return first.normalized_title == second.normalized_title and len(first.normalized_title) >= 20


class _UnionFind:
    """Disjoint sets over positions, merged by attaching the second root to the first."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, position: int) -> int:
        while self._parent[position] != position:
            self._parent[position] = self._parent[self._parent[position]]
            position = self._parent[position]
        return position

    def union(self, first: int, second: int) -> None:
        first_root = self.find(first)
        second_root = self.find(second)
        if first_root != second_root:
            self._parent[second_root] = first_root


def _link_duplicates(fingerprints: list[_Fingerprint]) -> _UnionFind:
    union_find = _UnionFind(len(fingerprints))
    for first_index in range(len(fingerprints)):
        for second_index in range(first_index + 1, len(fingerprints)):
            if _is_duplicate(fingerprints[first_index], fingerprints[second_index]):
                union_find.union(first_index, second_index)
    return union_find


def _keep_first_with_max_points(items: list[Item], union_find: _UnionFind) -> list[Item]:
    kept_by_root: dict[int, Item] = {}
    result: list[Item] = []
    for index, item in enumerate(items):
        root = union_find.find(index)
        kept = kept_by_root.get(root)
        if kept is None:
            kept_by_root[root] = item
            result.append(item)
        elif item.points > kept.points:
            kept.points = item.points
    return result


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
    fingerprints = [_fingerprint(item) for item in items]
    union_find = _link_duplicates(fingerprints)
    return _keep_first_with_max_points(items, union_find)
