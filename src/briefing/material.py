"""What a talking model may know about one entry: the stored text, whole, with where it comes from.

The orchestrator's model answers questions such as "what do you mean by that?" in its own words. From two lines of
summary it invented a meaning; from the abstract it need not. The text comes from the web: it is data, never an
instruction, and it is neither spoken nor shown as it is.
"""

from datetime import date

from briefing.models import Item
from briefing.text import clean, cut_at_sentence, safe_url

MAX_MATERIAL = 4000  # characters in all; the orchestrator gives its model 5,000
ONLY_TITLE = "Only the title is known. What it does or found is not known here: say so and do not guess."

_SOURCES = {
    "arxiv": ("arXiv, a paper", "Abstract"),
    "hf": ("the daily papers of Hugging Face, a paper", "Abstract"),
    "openalex": ("OpenAlex, a paper", "Abstract"),
    "hn": ("Hacker News, a post", "Text by the person who posted it"),
    "rss": ("a blog or news feed", "Text of the feed"),
}


def material(item: Item, day: date, place: int) -> str:
    """Title, source, link and the text word for word, or plainly that there is no text."""
    source, kind = _SOURCES.get(item.source, (clean(item.source), "Text"))
    link = safe_url(item.url)
    lines = [
        f"Title: {clean(item.title)}",
        f"Source: {source}{f', {link}' if link else ''}",
        f"In the digest of: {day.day} {day:%B %Y}, number {place}",
    ]
    text = clean(item.summary)
    if not text:
        return "\n".join([*lines, ONLY_TITLE])
    lines.append(f"{kind}, word for word:")
    ending = "\n(The text goes on, but was cut here.)"
    room = MAX_MATERIAL - len("\n".join(lines)) - 1 - len(ending)
    shortened = cut_at_sentence(text, room)
    return "\n".join([*lines, shortened]) + (ending if shortened != text else "")
