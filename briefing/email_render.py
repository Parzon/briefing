"""Render the digest as plain text and as HTML.

Every piece of text here came from the web or from a model, so it is untrusted:
escape it, and take links only from the item itself.
"""
import datetime


def subject(date: datetime.date, n: int) -> str:
    """ "Briefing 2026-12-28: 3 items" (and "1 item" for one). """
    raise NotImplementedError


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
    raise NotImplementedError


def render_html(entries: list[dict], date: datetime.date) -> str:
    """HTML digest with the same content.

    Requirements: an <h1> with "Briefing <date>"; one <ol> with one <li> per entry;
    each title is a link <a href="URL">TITLE</a> whose href is the item's url;
    title, summary, reason, source and the url inside href are all HTML-escaped
    (including double quotes); no <img>, <script>, <style> or <iframe> tags and no
    inline event handlers; with no entries, a paragraph saying "No items today." and no <ol>.
    """
    raise NotImplementedError
