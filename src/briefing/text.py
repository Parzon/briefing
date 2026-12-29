"""Make text from outside fit to show: one tidy line, a bounded length, a link that may be followed."""

from urllib.parse import SplitResult, urlsplit

MAX_URL = 1024  # longer URLs are not linked
BIDI_CONTROLS = frozenset(chr(c) for c in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)))
ELLIPSIS = "…"


def _is_control_or_bidi(ch: str) -> bool:
    return ord(ch) <= 31 or 127 <= ord(ch) <= 159 or ch in BIDI_CONTROLS


def clean(text: str) -> str:
    """Make untrusted text a single tidy line.

    1. Every character for which str.isspace() is true (newline, tab, non-breaking space, ...)
       becomes a space.
    2. Remaining control characters (code points 0 to 31 and 127 to 159) and the bidirectional
       control characters in BIDI_CONTROLS (U+202A to U+202E, U+2066 to U+2069) are removed.
       Everything else is kept, including the zero-width joiner used inside emoji.
    3. Runs of spaces become one space and leading and trailing spaces are removed.
    clean("  Big\\n\\tnews\\x00!\\u202e ") == "Big news!"
    """
    chars = []
    for ch in text:
        if ch.isspace():
            chars.append(" ")
        elif _is_control_or_bidi(ch):
            continue
        else:
            chars.append(ch)
    return " ".join("".join(chars).split())


def shorten(text: str, limit: int) -> str:
    """Text of at most `limit` characters (code points): unchanged when it fits, otherwise its first
    limit - 1 characters followed by "…" (U+2026). shorten("abcdef", 4) == "abc…"."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    return text[: limit - 1] + ELLIPSIS


def cut_at_sentence(text: str, limit: int) -> str:
    """At most `limit` characters: unchanged when it fits, otherwise up to the last sentence that ends in time, or the
    last word when there is none."""
    if len(text) <= limit:
        return text
    head = text[: limit + 1]
    end = max(head.rfind(stop) for stop in (". ", "! ", "? "))
    return head[: end + 1] if end > 0 else head[:limit].rsplit(" ", 1)[0]


def safe_url(url: str) -> str | None:
    """The URL to link to, or None when it must not be linked.

    Leading and trailing whitespace is stripped first. The stripped URL is rejected (None) when
    it is empty; is longer than MAX_URL characters; contains any whitespace character, control
    character (code points 0 to 31 and 127 to 159) or character in BIDI_CONTROLS; cannot be split
    by urllib.parse.urlsplit (ValueError); has a scheme other than http or https (compared
    lower-cased); or has an empty network location (netloc). Otherwise the stripped URL is
    returned unchanged (no case changes, no normalisation).
    """
    stripped = url.strip()
    if not stripped or len(stripped) > MAX_URL or _has_forbidden_character(stripped):
        return None
    parts = _split_url(stripped)
    if parts is None or parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    return stripped


def _has_forbidden_character(text: str) -> bool:
    return any(ch.isspace() or _is_control_or_bidi(ch) for ch in text)


def _split_url(url: str) -> SplitResult | None:
    try:
        return urlsplit(url)
    except ValueError:
        return None
