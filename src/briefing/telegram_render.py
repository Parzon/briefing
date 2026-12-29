"""Render the digest as Telegram messages (MarkdownV2) with an inline keyboard per entry.

Entries have the same shape as in briefing/email_render.py:
    {"item": Item, "summary": str, "reason": str, "score": float}

Every piece of text here came from the web or from a model, so it is untrusted: it is cleaned,
shortened and escaped so it can never open, close or break formatting, and links are taken only
from item.url after checking them.

Telegram MarkdownV2 rules followed here (from the Bot API documentation):
- Inside the (...) part of an inline link, every ")" and every "\\" must be escaped with a
  preceding "\\". Nothing else is escaped there.
- In all other places (plain text and the [...] text of a link) each of these characters must
  be escaped with a preceding "\\":  \\ _ * [ ] ( ) ~ ` > # + - = | { } . !
  (the backslash itself is escaped too, so a "\\" from the web never escapes what follows it).
- A message may hold at most 4096 characters. Telegram counts UTF-16 code units, so a character
  outside the Basic Multilingual Plane (such as an emoji) counts 2. We measure the MarkdownV2
  source text, escapes included, which is never shorter than what Telegram counts.
- callback_data of an inline keyboard button may hold at most 64 bytes (UTF-8).
"""

import datetime
import hashlib
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

from briefing.models import Item

MAX_MESSAGE = 4096  # UTF-16 code units per message text
MAX_ENTRIES_PER_MESSAGE = 20  # keeps the keyboard at 60 buttons or fewer
MAX_CALLBACK_BYTES = 64  # UTF-8 bytes of callback_data
MAX_URL = 1024  # longer URLs are not linked
LIMITS = {"title": 200, "source": 40, "tags": 100, "reason": 300}  # characters, after cleaning
SPECIAL = "\\_*[]()~`>#+-=|{}.!"
BIDI_CONTROLS = frozenset(chr(c) for c in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)))
ELLIPSIS = "…"
BUTTONS = (("up", "\U0001f44d"), ("down", "\U0001f44e"), ("save", "Save"))


def _is_control_or_bidi(ch: str) -> bool:
    return ord(ch) <= 31 or 127 <= ord(ch) <= 159 or ch in BIDI_CONTROLS


def _escape_specials(text: str, specials: str) -> str:
    return "".join("\\" + ch if ch in specials else ch for ch in text)


def escape_text(text: str) -> str:
    """Escape text for plain MarkdownV2 text or link text: put "\\" before every character in SPECIAL.

    Each character is escaped once, in a single pass. Examples as Python string literals:
    escape_text("\\\\*") == "\\\\\\\\\\\\*"
    (a backslash followed by a star becomes backslash-backslash, backslash-star).
    escape_text("v1.2 (beta)!") == "v1\\\\.2 \\\\(beta\\\\)\\\\!"
    All other characters, including letters outside ASCII, emoji, "<", "&", "'", '"', ",", ":", "/",
    "?", "%" and "@", are left alone.
    """
    return _escape_specials(text, SPECIAL)


def escape_url(url: str) -> str:
    """Escape a URL for the (...) part of an inline link: only ")" and "\\" get a "\\" before them.

    As a Python string literal: escape_url("https://e.example/a_(b)") == "https://e.example/a_(b\\\\)"
    """
    return _escape_specials(url, ")\\")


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


def utf16_len(text: str) -> int:
    """Length in UTF-16 code units, as Telegram counts: utf16_len("a\U0001f680") == 3."""
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)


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


def callback_data(action: str, item: Item) -> str:
    """callback_data for one button: at most MAX_CALLBACK_BYTES bytes in UTF-8.

    key = "id:<item.id>" when item.id is not None (also when it is 0), else "u:" + item.url
    (the url exactly as stored). data = action + "|" + key. When data encoded as UTF-8 is at most
    64 bytes it is returned; otherwise the result is action + "|h:" + the first 32 hex digits of
    hashlib.sha256(key.encode("utf-8")).hexdigest().
    callback_data("up", Item(source="hn", url="https://x.example/", title="t", id=7)) == "up|id:7"
    """
    key = _callback_key(item)
    data = action + "|" + key
    if len(data.encode("utf-8")) <= MAX_CALLBACK_BYTES:
        return data
    return action + "|h:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _callback_key(item: Item) -> str:
    return f"id:{item.id}" if item.id is not None else "u:" + item.url


@dataclass(frozen=True)
class _PreparedEntry:
    title: str
    source: str
    tags: str
    reason: str
    url: str | None


def _prepare_entry(entry: dict) -> _PreparedEntry:
    item = entry["item"]
    title = shorten(clean(item.title), LIMITS["title"]) or "(untitled)"
    return _PreparedEntry(
        title=title,
        source=shorten(clean(item.source), LIMITS["source"]),
        tags=shorten(clean(", ".join(item.tags)), LIMITS["tags"]),
        reason=shorten(clean(entry["reason"]), LIMITS["reason"]),
        url=safe_url(item.url),
    )


def _link_text(title: str, url: str | None) -> str:
    return f"[{escape_text(title)}]({escape_url(url)})" if url is not None else escape_text(title)


def _first_line(number: int, entry: dict, prepared: _PreparedEntry) -> str:
    first = (
        f"{number}\\. {_link_text(prepared.title, prepared.url)} "
        f"\\({escape_text(prepared.source)}, score {escape_text(f'{entry["score"]:.1f}')}\\)"
    )
    if prepared.tags:
        first += f" \\[{escape_text(prepared.tags)}\\]"
    return first


def _body_lines(entry: dict, prepared: _PreparedEntry, truncated_prefix: str | None) -> list[str]:
    lines: list[str] = []
    if truncated_prefix is not None:
        lines.append(escape_text(truncated_prefix) + ELLIPSIS)
    else:
        summary = clean(entry["summary"])
        if summary:
            lines.append(escape_text(summary))
    if prepared.reason:
        lines.append("_Why:_ " + escape_text(prepared.reason))
    return lines


def _render_entry(entry: dict, number: int, truncated_prefix: str | None = None) -> str:
    prepared = _prepare_entry(entry)
    return "\n".join([_first_line(number, entry, prepared), *_body_lines(entry, prepared, truncated_prefix)])


def _header(k: int, date: datetime.date) -> str:
    header = "*" + escape_text(f"Briefing {date.isoformat()}") + "*"
    if k >= 2:
        header += f" \\(part {k}\\)"
    return header


def render_entry(entry: dict, number: int) -> str:
    """One entry as MarkdownV2, lines joined with "\\n" and no trailing newline. The template is the
    raw message text (each backslash shown is one backslash character):

        <number>\\. <link> \\(<source>, score <score>\\) \\[<tags>\\]
        <summary>
        _Why:_ <reason>

    - The fields are cleaned with clean() and then shortened with shorten() to LIMITS: title 200,
      source 40, tags 100 (the item's tags joined with ", " before cleaning), reason 300. The
      summary is cleaned but not shortened here. A title that is empty after cleaning becomes
      "(untitled)".
    - <link> is "[" + escape_text(title) + "](" + escape_url(url) + ")" where url is
      safe_url(item.url); when safe_url gives None it is just escape_text(title).
    - <score> is escape_text(f"{score:.1f}") (raw text: 8.5 gives 8\\.5 and -1 gives \\-1\\.0).
    - The " \\[<tags>\\]" part is left out when the tags text is empty; the summary line is left
      out when the summary is empty; the "_Why:_ " line is left out when the reason is empty.
    - Every field is passed through escape_text (the url through escape_url) exactly once.
    """
    return _render_entry(entry, number)


class _MessagePacker:
    def __init__(self, date: datetime.date) -> None:
        self._date = date
        self._results: list[dict] = []
        self._current: list[tuple[int, dict, str]] = []

    def _next_header(self) -> str:
        return _header(len(self._results) + 1, self._date)

    def _keyboard_rows(self) -> list[list[dict[str, str]]]:
        return [
            [
                {"text": f"{number} {label}", "callback_data": callback_data(action, entry["item"])}
                for action, label in BUTTONS
            ]
            for number, entry, _ in self._current
        ]

    def _flush(self) -> None:
        if not self._current:
            return
        header = self._next_header()
        text = header + "\n\n" + "\n\n".join(rendered for _, _, rendered in self._current)
        self._results.append(
            {
                "text": text,
                "parse_mode": "MarkdownV2",
                "reply_markup": {"inline_keyboard": self._keyboard_rows()},
            }
        )
        self._current.clear()

    def _truncated_render(self, entry: dict, number: int, header: str) -> str:
        cleaned_summary = clean(entry["summary"])
        lo, hi, best = 0, len(cleaned_summary), 0
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _render_entry(entry, number, truncated_prefix=cleaned_summary[:mid])
            if utf16_len(header + "\n\n" + candidate) <= MAX_MESSAGE:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return _render_entry(entry, number, truncated_prefix=cleaned_summary[:best])

    def _add_first_entry(self, number: int, entry: dict) -> None:
        header = self._next_header()
        rendered = _render_entry(entry, number)
        if utf16_len(header + "\n\n" + rendered) <= MAX_MESSAGE:
            self._current.append((number, entry, rendered))
            return
        self._current.append((number, entry, self._truncated_render(entry, number, header)))
        self._flush()

    def add_entry(self, number: int, entry: dict) -> None:
        while True:
            if not self._current:
                self._add_first_entry(number, entry)
                return
            if len(self._current) >= MAX_ENTRIES_PER_MESSAGE:
                self._flush()
                continue
            header = self._next_header()
            rendered = _render_entry(entry, number)
            tentative = header + "\n\n" + "\n\n".join([r for _, _, r in self._current] + [rendered])
            if utf16_len(tentative) <= MAX_MESSAGE:
                self._current.append((number, entry, rendered))
                return
            self._flush()

    def finish(self) -> list[dict]:
        if self._current:
            self._flush()
        return self._results


def render_messages(entries: list[dict], date: datetime.date) -> list[dict]:
    """The digest as a list of Telegram sendMessage payloads.

    Each message is {"text": str, "parse_mode": "MarkdownV2", "reply_markup": {"inline_keyboard": rows}}.
    The text is a header line, a blank line, then the entries separated by one blank line
    ("\\n\\n"), with no trailing newline. Entries are numbered from 1 in the order given across
    all messages (numbers continue in later messages).

    Header of message k, as raw text: *Briefing 2026\\-12\\-28* for k = 1 and
    *Briefing 2026\\-12\\-28* \\(part k\\) for k >= 2 (the date is escaped with escape_text).

    rows has one row per entry in that message, in the same order. The row of entry number n is
    three buttons: {"text": "<n> \U0001f44d", "callback_data": callback_data("up", item)},
    {"text": "<n> \U0001f44e", "callback_data": callback_data("down", item)} and
    {"text": "<n> Save", "callback_data": callback_data("save", item)}. Button text is plain text
    (not MarkdownV2) and is not escaped.

    Packing, entry by entry in order: an entry goes into the current message unless the message
    already holds MAX_ENTRIES_PER_MESSAGE entries, or adding it would make the text longer than
    MAX_MESSAGE UTF-16 code units; then the current message is finished and the entry starts the
    next message. An entry is never split across messages.

    An entry too long for a message on its own (header + "\\n\\n" + entry longer than MAX_MESSAGE)
    is shortened: its summary line becomes escape_text(p) + "…", where p is the longest prefix
    (in code points) of the cleaned summary for which the message fits. The prefix is used as it
    is (it may end with a space). A shortened entry is always alone in its message: the next entry
    starts a new message. The limits on the other fields guarantee that they always fit.

    With no entries, the result is one message {"text": ..., "parse_mode": "MarkdownV2"} with no
    "reply_markup" key, whose text is the header, two newlines, and the raw text No items today\\.
    (one backslash before the final period).
    """
    if not entries:
        return [{"text": _header(1, date) + "\n\nNo items today\\.", "parse_mode": "MarkdownV2"}]
    packer = _MessagePacker(date)
    for number, entry in enumerate(entries, start=1):
        packer.add_entry(number, entry)
    return packer.finish()
