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
from dataclasses import dataclass
from typing import Optional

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
    action: str          # one of ACTIONS


class VoteError(ValueError):
    """A rejected update. `reason` is one of REASONS."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def parse_update(update, allowed_users) -> Optional[Vote]:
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
    raise NotImplementedError


def process_updates(store, updates: list, allowed_users) -> dict:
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
    raise NotImplementedError
