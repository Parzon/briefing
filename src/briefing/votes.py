"""Votes from the Telegram buttons under each digest item.

Pressing a button makes Telegram send the bot an update like this one (only the fields
used here are shown; real updates carry more keys, which are ignored):

    {"update_id": 900001,
     "callback_query": {"id": "4382bfdwdsb323b2d9",
                        "from": {"id": 111, "is_bot": False, "first_name": "Asha"},
                        "data": "br:42:up"}}

The callback data is "br:<item id>:<action>". The action is "up", "down" or "paper"
("paper" means: send me the full paper). Updates of other kinds (for example a plain text
message, which has a "message" key instead of "callback_query") are not votes.

Votes are kept in the Store (briefing/store.py), which gains a `votes` table and these
methods:

    Store.add_vote(vote: Vote) -> bool
        Store the vote and return True. If a vote with the same update_id is already
        stored, store nothing and return False, even when the other fields differ
        (Telegram can deliver one update twice). If vote.item_id is not the row id of a
        stored item, raise ValueError and store nothing (this check comes first).

    Store.votes_for(item_id: int) -> list[Vote]
        The whole history: every stored vote on that item, as Vote objects, ordered by
        update_id ascending. An item with no votes (or an unknown id) gives [].

    Store.vote_counts(item_id: int) -> dict
        {"up": int, "down": int, "paper": int}, always with all three keys. Each user
        counts once per item: only that user's LATEST vote on the item is counted, where
        latest means the highest update_id, whatever order the votes were stored in.
        Earlier votes stay in the history but are not counted.

    Store.vote_totals() -> dict
        {item_id: vote_counts(item_id)} for every item that has at least one stored vote.

Votes survive closing and reopening the database file. A database file written before
this change (an items table with or without the tags column, and no votes table) must be
upgraded in place when Store(path) opens it: every existing item keeps its row, its id and
its fields, and votes can be added afterwards. Opening an upgraded file again must work
and keep its votes. All existing Store behaviour stays as it is.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Protocol

from briefing.models import Item

PREFIX = "br:"
ACTIONS = ("up", "down", "paper")
MAX_DATA_BYTES = 64

# The reasons a VoteError can carry.
REASONS = ("malformed", "foreign_user", "foreign_data", "bad_data", "bad_item", "bad_action")


@dataclass(frozen=True)
class Vote:
    update_id: int
    user_id: int
    item_id: int
    action: str  # one of ACTIONS


class VoteError(ValueError):
    """A rejected update. `reason` is one of REASONS."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _VoteStore(Protocol):
    def get(self, item_id: int) -> Item | None: ...

    def add_vote(self, vote: Vote) -> bool: ...


@dataclass(frozen=True)
class _CallbackData:
    user_id: int
    is_bot: bool
    data: str


def _is_valid_update_id(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _require_update_id(update: dict) -> int:
    if "update_id" not in update or not _is_valid_update_id(update["update_id"]):
        raise VoteError("malformed")
    return update["update_id"]


def _extract_callback(update: dict) -> _CallbackData:
    query = update["callback_query"]
    if not isinstance(query, dict):
        raise VoteError("malformed")
    sender = query.get("from")
    if not isinstance(sender, dict):
        raise VoteError("malformed")
    user_id = sender.get("id")
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        raise VoteError("malformed")
    data = query.get("data")
    if not isinstance(data, str):
        raise VoteError("malformed")
    return _CallbackData(user_id=user_id, is_bot=sender.get("is_bot") is True, data=data)


def _require_allowed_sender(callback: _CallbackData, allowed_users: Collection[int]) -> None:
    if callback.is_bot or callback.user_id not in allowed_users:
        raise VoteError("foreign_user")


def _require_data_within_limit(data: str) -> None:
    if len(data.encode("utf-8")) > MAX_DATA_BYTES:
        raise VoteError("bad_data")


def _split_callback_data(data: str) -> tuple[str, str]:
    if not data.startswith(PREFIX):
        raise VoteError("foreign_data")
    rest = data[len(PREFIX) :]
    if rest.count(":") != 1:
        raise VoteError("bad_data")
    item_part, action = rest.split(":")
    return item_part, action


def _require_item_id(item_part: str) -> int:
    if not 1 <= len(item_part) <= 12 or item_part[0] == "0" or any(c < "0" or c > "9" for c in item_part):
        raise VoteError("bad_item")
    return int(item_part)


def _require_action(action: str) -> str:
    if action not in ACTIONS:
        raise VoteError("bad_action")
    return action


def parse_update(update: object, allowed_users: Collection[int]) -> Vote | None:
    """Turn one Telegram update into a Vote, return None for updates that are not votes,
    or raise VoteError(reason) for a bad or foreign one.

    `allowed_users` is a collection of Telegram user ids (ints) whose votes are accepted.

    The checks run in this order and the FIRST one that fails decides the outcome:

      1. `update` is a dict and update["update_id"] is an int (bool does not count as an
         int) that is >= 0. Otherwise: VoteError("malformed").
      2. "callback_query" is not a key of `update`: return None (not a vote).
      3. update["callback_query"] is a dict; its "from" is a dict whose "id" is an int
         (not a bool); its "data" is a str. Otherwise: VoteError("malformed").
      4. The sender is a bot (callback_query["from"]["is_bot"] is True; a missing "is_bot"
         means not a bot) or the sender's id is not in `allowed_users`:
         VoteError("foreign_user").
      5. The data is longer than MAX_DATA_BYTES (64) bytes when encoded as UTF-8:
         VoteError("bad_data").
      6. The data does not start with PREFIX "br:" (case-sensitive): VoteError("foreign_data")
         (a button that belongs to something else).
      7. What follows "br:" does not contain exactly one ":": VoteError("bad_data").
      8. The part before that ":" is not an item id: VoteError("bad_item"). An item id is
         1 to 12 ASCII digits "0"-"9" whose first digit is not "0". So "0", "007", "+5",
         " 5", "5 ", "" and digits from other scripts (such as "٤٢") are all bad.
      9. The part after that ":" is not exactly one of ACTIONS (case-sensitive):
         VoteError("bad_action").

    On success return Vote(update_id, user_id=<sender id>, item_id=<int of the item id>,
    action=<action>).
    """
    if not isinstance(update, dict):
        raise VoteError("malformed")
    update_id = _require_update_id(update)
    if "callback_query" not in update:
        return None
    callback = _extract_callback(update)
    _require_allowed_sender(callback, allowed_users)
    _require_data_within_limit(callback.data)
    item_part, action = _split_callback_data(callback.data)
    return Vote(
        update_id=update_id,
        user_id=callback.user_id,
        item_id=_require_item_id(item_part),
        action=_require_action(action),
    )


@dataclass
class _BatchCounts:
    stored: int = 0
    duplicate: int = 0
    ignored: int = 0
    rejected: dict[str, int] = field(default_factory=dict)
    largest_valid: int | None = None

    def note_valid_update_id(self, update: object) -> None:
        if isinstance(update, dict) and "update_id" in update and _is_valid_update_id(update["update_id"]):
            update_id = update["update_id"]
            if self.largest_valid is None or update_id > self.largest_valid:
                self.largest_valid = update_id

    def note_rejection(self, reason: str) -> None:
        self.rejected[reason] = self.rejected.get(reason, 0) + 1

    def result(self) -> dict[str, int | dict[str, int] | None]:
        return {
            "stored": self.stored,
            "duplicate": self.duplicate,
            "ignored": self.ignored,
            "rejected": self.rejected,
            "next_offset": None if self.largest_valid is None else self.largest_valid + 1,
        }


def _process_one(
    store: _VoteStore, update: object, allowed_users: Collection[int], counts: _BatchCounts
) -> None:
    try:
        vote = parse_update(update, allowed_users)
    except VoteError as exc:
        counts.note_rejection(exc.reason)
        return
    if vote is None:
        counts.ignored += 1
        return
    if store.get(vote.item_id) is None:
        counts.note_rejection("unknown_item")
        return
    if store.add_vote(vote):
        counts.stored += 1
    else:
        counts.duplicate += 1


def process_updates(
    store: _VoteStore, updates: list[object], allowed_users: Collection[int]
) -> dict[str, int | dict[str, int] | None]:
    """Parse and store a batch of updates (as Telegram's getUpdates returns them).

    For each update, in list order:
      - parse_update gives None: count it as "ignored";
      - parse_update raises VoteError: count it under its reason in "rejected";
      - the vote's item_id is not the id of an item in `store` (store.get(item_id) is None):
        count it under "unknown_item" in "rejected" and store nothing;
      - otherwise store.add_vote(vote): True counts as "stored", False as "duplicate"
        (a second copy of an update_id, also within the same batch).
    One bad update never stops the others.

    Returns {"stored": int, "duplicate": int, "ignored": int, "rejected": {reason: count},
    "next_offset": int or None}. "rejected" holds only the reasons that occurred.
    "next_offset" is 1 + the largest update_id among ALL updates of the batch that have a
    valid update_id (check 1 of parse_update passes), whatever happened to them afterwards
    (ignored, rejected, unknown item or duplicate), so that Telegram does not send them
    again; it is None when no update has a valid update_id.
    """
    counts = _BatchCounts()
    for update in updates:
        # Track next_offset independently of the outcome of parse_update.
        counts.note_valid_update_id(update)
        _process_one(store, update, allowed_users, counts)
    return counts.result()
