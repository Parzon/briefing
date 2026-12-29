"""Render the digest as plain text and as HTML.

Every piece of text here came from the web or from a model, so it is untrusted:
escape it, and take links only from the item itself.
"""

import datetime
import html
from collections.abc import Sequence

from briefing.reading_list import ReadingEntry


def subject(date: datetime.date, n: int, reading_count: int = 0) -> str:
    """ "Briefing 2026-12-28: 3 items" (and "1 item" for one), with ", 2 from your reading list" if there are any."""
    noun = "item" if n == 1 else "items"
    reading = f", {reading_count} from your reading list" if reading_count else ""
    return f"Briefing {date.isoformat()}: {n} {noun}{reading}"


def render_text(
    entries: list[dict],
    date: datetime.date,
    reading: Sequence[ReadingEntry] = (),
    notes: Sequence[str] = (),
) -> str:
    """Plain-text digest. Each entry is {"item": Item, "summary": str, "reason": str, "score": float}.

    Format, exactly (see tests/fixtures/digest_expected.txt):

        Briefing 2026-12-28
        <blank line>
        1. <title> (<source>, score <score with one decimal>)
           <summary>
           Why: <reason>
           <url>
        <blank line>
        2. ...

    Entries are numbered from 1 in the order given, separated by one blank line, and the text
    ends with a single newline. With no entries the body is the header, a blank line, and
    the line "No items today."

    With `reading`, the owner's own list comes first, under "From your reading list", and what the
    program found follows under "Found for you". With `notes`, remarks about the run itself come last,
    under "Notes".
    """
    parts = [f"Briefing {date.isoformat()}"]
    if reading:
        lines = [f"- {entry.text}" + _link_line(entry) for entry in reading]
        parts.append("From your reading list\n" + "\n".join(lines))
        parts.append("Found for you")
    parts.append(_entries_text(entries))
    if notes:
        parts.append("Notes\n" + "\n".join(f"- {note}" for note in notes))
    return "\n\n".join(parts) + "\n"


def _link_line(entry: ReadingEntry) -> str:
    return f"\n  {entry.url}" if entry.url and entry.url != entry.text else ""


def _entries_text(entries: list[dict]) -> str:
    if not entries:
        return "No items today."
    blocks = []
    for index, entry in enumerate(entries, start=1):
        item = entry["item"]
        tags = f" [{', '.join(item.tags)}]" if item.tags else ""
        blocks.append(
            f"{index}. {item.title} ({item.source}, score {entry['score']:.1f}){tags}\n"
            f"   {entry['summary']}\n"
            f"   Why: {entry['reason']}\n"
            f"   {item.url}"
        )
    return "\n\n".join(blocks)


def render_html(
    entries: list[dict],
    date: datetime.date,
    reading: Sequence[ReadingEntry] = (),
    notes: Sequence[str] = (),
) -> str:
    """HTML digest with the same content.

    Requirements: an <h1> with "Briefing <date>"; one <ol> with one <li> per entry;
    each title is a link <a href="URL">TITLE</a> whose href is the item's url;
    title, summary, reason, source and the url inside href are all HTML-escaped
    (including double quotes); no <img>, <script>, <style> or <iframe> tags and no
    inline event handlers; with no entries, a paragraph saying "No items today." and no <ol>.
    `reading` and `notes` are placed as in render_text, each a heading and a <ul>.
    """
    lines = [f"<h1>{html.escape(f'Briefing {date.isoformat()}', quote=True)}</h1>"]
    if reading:
        lines.extend(["<h2>From your reading list</h2>", "<ul>"])
        lines.extend(f"<li>{_reading_html(entry)}</li>" for entry in reading)
        lines.extend(["</ul>", "<h2>Found for you</h2>"])
    lines.extend(_entries_html(entries))
    if notes:
        lines.extend(["<h2>Notes</h2>", "<ul>"])
        lines.extend(f"<li>{html.escape(note, quote=True)}</li>" for note in notes)
        lines.append("</ul>")
    return "\n".join(lines) + "\n"


def _reading_html(entry: ReadingEntry) -> str:
    text = html.escape(entry.text, quote=True)
    return f'<a href="{html.escape(entry.url, quote=True)}">{text}</a>' if entry.url else text


def _entries_html(entries: list[dict]) -> list[str]:
    if not entries:
        return ["<p>No items today.</p>"]
    lines = ["<ol>"]
    for entry in entries:
        item = entry["item"]
        tags = f" [{html.escape(', '.join(item.tags), quote=True)}]" if item.tags else ""
        lines.append("<li>")
        lines.append(
            f'<a href="{html.escape(item.url, quote=True)}">'
            f"{html.escape(item.title, quote=True)}</a> "
            f"({html.escape(item.source, quote=True)}, score {entry['score']:.1f}){tags}"
        )
        lines.append(f"<p>{html.escape(entry['summary'], quote=True)}</p>")
        lines.append(f"<p>Why: {html.escape(entry['reason'], quote=True)}</p>")
        lines.append("</li>")
    lines.append("</ol>")
    return lines
