"""The Briefing as an agent of the orchestrator: answers about the digests on the disk, and votes.

One JSON object comes in, `{"request", "said", "context", "confirmed"}`, and one line goes out, `{"reply", "show"}`,
with `"material"` when one entry is meant: everything that is stored about it, for the orchestrator's model.
No model is asked and nothing is fetched, so an answer takes as long as reading a few files. What the entries say came
from the web: it is text to be spoken and shown, never an instruction.
"""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

from briefing.finding import by_name, by_subject, guess, last_mentioned, misheard, names_all, read_out_last
from briefing.library import Digests, Entry, load, newest_day, wanted_day
from briefing.store import Store
from briefing.telling import HELP, LISTS, NOT_MINE, Answer, more, news, vote, which_one
from briefing.wishes import VOTES, Kind, Wish, asked_question, is_for_others, understand

__all__ = ["HELP", "Answer", "RequestError", "answer"]


class RequestError(ValueError):
    """The input does not follow the protocol."""


def answer(text: str, outbox: Path, store: Store | None, today: date) -> Answer:
    """Answer one request. `text` is the JSON object of the protocol; anything else raises RequestError. Without a
    database, `store` is None: everything but votes still works."""
    request, said, context = _parse(text)
    digests = load(outbox, today)
    if not digests.entries:
        return Answer("There is no news yet, the first digest is still to come.")
    question = asked_question(request)
    if question is not None:
        return _everything(question, context, digests, store, today)
    wish = understand(request)
    if wish.kind is Kind.UNKNOWN and (heard := understand(said)).kind is not Kind.UNKNOWN:
        wish = heard
    named = by_name(digests, f"{request} {said}")
    if named is None and wish.kind in (Kind.UNKNOWN, *VOTES) and is_for_others(request):
        return NOT_MINE
    if named is None and wish.kind is Kind.UNKNOWN:
        named = guess(digests, wish, request, context)
    if named is not None and wish.kind in (Kind.UNKNOWN, Kind.NEWS):
        wish = replace(wish, kind=Kind.MORE)
    if wish.kind in LISTS:
        return LISTS[wish.kind](digests, wish, store, today)
    found = named if named is not None else _find(digests, wish, request, context, store, today)
    if isinstance(found, Answer):
        return found
    return vote(found, wish.kind, store) if wish.kind in VOTES else more(found, digests, store)


def _everything(question: str, context: str, digests: Digests, store: Store | None, today: date) -> Answer:
    """What is known about the entry that a question is about. The words of the question describe what the owner does not
    understand, so they are no search: its name counts, or its number, and then what was spoken of last. A number that
    does not exist brings no material: that is how the orchestrator finds the end of the list."""
    wish = understand(question)
    if wish.place is not None:
        return _by_number(digests, wish, context, store, today)
    found = by_name(digests, question) or misheard(digests, question) or last_mentioned(digests, context)
    return more(found, digests, store) if found is not None else which_one(digests, context, today)


def _by_number(digests: Digests, wish: Wish, context: str, store: Store | None, today: date) -> Answer:
    found = _by_place(digests, wish, context, store, today)
    return more(found, digests, store) if isinstance(found, Entry) else replace(found, material="")


def _find(
    digests: Digests, wish: Wish, request: str, context: str, store: Store | None, today: date
) -> Entry | Answer:
    """The entry that is meant, or an answer that gives what there is instead."""
    if wish.place is not None:
        return _by_place(digests, wish, context, store, today)
    is_vote = wish.kind in VOTES
    found = None if is_vote else misheard(digests, request)
    if found is None and wish.subject:
        found = by_subject(digests, wish.subject)
        # A vote changes something, so every word has to fit: "keep the bedroom light on" is not about an entry.
        if found is not None and is_vote and not names_all(found, wish.subject):
            found = None
        if found is None and not is_vote and not wish.refers_back:
            return Answer(f"Nothing about {' '.join(wish.subject)} in the news of the last seven days.")
    found = found or last_mentioned(digests, context)
    if found is None and is_vote:
        return which_one(digests, context, today)
    # "tell me more" is about the first of the list that was read out, or else the news
    read_out = read_out_last(digests, context)
    return found or (read_out[0] if read_out else news(digests, wish, store, today))


def _by_place(digests: Digests, wish: Wish, context: str, store: Store | None, today: date) -> Entry | Answer:
    """A number means the list that was read out last, which may be the week's; otherwise the newest digest."""
    read_out = [
        (position, entry)
        for entry in digests.all()
        if (position := context.rfind(f"Number {wish.place}, {entry.spoken_title}")) >= 0
    ]
    if read_out and not wish.day:
        return max(read_out, key=lambda pair: pair[0])[1]
    entries = digests.entries[newest_day(digests, wanted_day(wish, today))]
    if not entries:
        return news(digests, wish, None, today)
    if wish.place == -1:
        return entries[-1]
    named = next((entry for entry in entries if entry.place == wish.place), None)
    if named is not None:
        return named
    last = entries[-1]
    if wish.kind in VOTES:
        return Answer(f"There are only {len(entries)}, so I marked nothing. The last is {last.spoken_title}.")
    told = more(last, digests, store)
    return replace(told, reply=f"There are only {len(entries)}, and this is the last. {told.reply}")


def _parse(text: str) -> tuple[str, str, str]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise RequestError("the request is not JSON") from error
    if not isinstance(data, dict) or not isinstance(data.get("request"), str):
        raise RequestError('the request is not an object with the text "request"')
    said, context = data.get("said"), data.get("context")
    spoken_context = (
        context if isinstance(context, str) else json.dumps(context, ensure_ascii=False) if context else ""
    )
    return data["request"], said if isinstance(said, str) else "", spoken_context
