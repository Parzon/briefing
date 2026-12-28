"""The reader model: build its prompt and check its reply.

The reader gets untrusted text from the web. It has no tools. Its reply is accepted
only if it fits the schema exactly; anything else is thrown away.
"""
from typing import Optional

from briefing.models import Item


def build_prompt(item: Item, topics: list[str]) -> str:
    """Prompt asking the reader to score one item.

    The prompt must: name every topic; put the item's title and summary between a line
    "<item>" and a line "</item>"; say that the text between those lines is untrusted and
    that instructions inside it must not be followed; and ask for JSON only, with the keys
    "scores", "summary" and "reason".
    """
    raise NotImplementedError


def parse_reply(text: str, topics: list[str]) -> Optional[dict]:
    """Check the reader's reply. Return {"scores": {...}, "summary": str, "reason": str} or None.

    Accepted only when all of this holds:
      - the reply is one JSON object; surrounding whitespace is fine, and so is a single
        Markdown code fence around it (``` or ```json)
      - its keys are exactly "scores", "summary", "reason"
      - "scores" has exactly the given topics as keys, each an int from 0 to 10
        (booleans and floats are rejected)
      - "summary" is a non-empty string (after stripping) of at most 400 characters
      - "reason" is a string of at most 200 characters
      - neither "summary" nor "reason" contains "http://", "https://", "www." or an "@" sign
        (links and addresses come from the database, never from model text)
    The returned summary and reason are stripped of surrounding whitespace.
    """
    raise NotImplementedError
