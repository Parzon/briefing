"""Render the digest as plain text and as HTML.

Every piece of text here came from the web or from a model, so it is untrusted:
escape it, and take links only from the item itself.
"""
import datetime
import html


def subject(date: datetime.date, n: int) -> str:
    """ "Briefing 2026-12-28: 3 items" (and "1 item" for one). """
    noun = "item" if n == 1 else "items"
    return f"Briefing {date.isoformat()}: {n} {noun}"


def render_text(entries: list[dict], date: datetime.date) -> str:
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
    """
    header = f"Briefing {date.isoformat()}"
    if not entries:
        return f"{header}\n\nNo items today.\n"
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
    return f"{header}\n\n" + "\n\n".join(blocks) + "\n"


def render_html(entries: list[dict], date: datetime.date) -> str:
    """HTML digest with the same content.

    Requirements: an <h1> with "Briefing <date>"; one <ol> with one <li> per entry;
    each title is a link <a href="URL">TITLE</a> whose href is the item's url;
    title, summary, reason, source and the url inside href are all HTML-escaped
    (including double quotes); no <img>, <script>, <style> or <iframe> tags and no
    inline event handlers; with no entries, a paragraph saying "No items today." and no <ol>.
    """
    lines = [f"<h1>{html.escape(f'Briefing {date.isoformat()}', quote=True)}</h1>"]
    if not entries:
        lines.append("<p>No items today.</p>")
        return "\n".join(lines) + "\n"
    lines.append("<ol>")
    for entry in entries:
        item = entry["item"]
        tags = (
            f" [{html.escape(', '.join(item.tags), quote=True)}]" if item.tags else ""
        )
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
    return "\n".join(lines) + "\n"
