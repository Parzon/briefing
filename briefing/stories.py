"""Running stories: items about the same thing, grouped across days.

A story is a group of items. assign_stories puts items into stories and keeps the result in
the Store, so that tomorrow's run continues today's stories.

The Store (briefing/store.py) keeps the stories in the same database file and gains at least
these three methods (add any other methods you need):

    Store.story_of(item_id: int) -> Optional[int]
        The id of the story the item belongs to, or None when it has none (or there is no
        such item).

    Store.stories() -> dict
        {story id: [member item ids, ascending]} for every story that has at least one
        member, with the keys in ascending order. A story retired by a merge is not included.

    Store.story_items(story_id: int) -> list[Item]
        The member items (with `id` set), oldest `published` first, ties by id ascending.
        [] for an unknown or retired story id.

Stories, assignments and the record of which ids were used survive closing and reopening
the database file. A database file written before this change (no story tables yet) must be
upgraded in place when Store(path) opens it: every existing item keeps its row and its id.
All existing Store behaviour stays as it is.
"""
from datetime import timedelta

from briefing.cluster import tokens

THRESHOLD = 0.5
WINDOW = timedelta(days=3)


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of the token sets of two titles, using briefing.cluster.tokens:
    len(A & B) / len(A | B). It is 0.0 when either title has no tokens.

    similarity("Gemma 4 released", "Gemma 4 is released today") == 0.6
    """
    raise NotImplementedError


def assign_stories(store, items) -> dict:
    """Put items into running stories, save the result in `store`, return {item id: story id}.

    `items` are Item objects that are already in `store` (as Store.add, get, all or since give
    them); their `id`, `title` and `published` are used.

    1. Check first: every item must have an `id` that is the row id of an item in `store`.
       Otherwise raise ValueError and change nothing at all (not even for the valid items).
    2. Items whose `published` is None are skipped: they get no story and are not in the result.
    3. The other items are processed one at a time, oldest `published` first, ties by id
       ascending, whatever order they were given in. An id given more than once is processed
       once.
    4. An item that already has a story, from an earlier call or from earlier in this call,
       is left as it is and changes nothing.
    5. A new item X is compared with every MEMBER: every item that already has a story (from
       an earlier call, or from earlier in this call) and whose `published` is at most WINDOW
       (3 days) away from X's `published`, in either direction. Exactly 3 days apart counts;
       3 days and 1 second does not (compare the datetimes, not calendar dates). X matches a
       member when similarity(X.title, member.title) >= THRESHOLD. Members from earlier calls
       are compared using the title and published stored in the database.
         - X matches no member: X starts a new story.
         - X matches members of exactly one story: X joins that story.
         - X matches members of two or more stories: those stories merge into the one with the
           smallest id (the oldest story). Every member of the other stories moves to it,
           including members far outside the window, the other ids are retired, and X joins it.
    6. Story ids are 1, 2, 3, ... in the order stories are started, counted across all calls
       on the same database file. An id is never used again: not after it was retired by a
       merge (even when it was the largest id so far) and not after the file is closed and
       reopened. Items that already have a story use up no ids.

    Returns {item id: story id} for every dated item in `items`, including items that already
    had a story, with each story id as it stands at the END of the call (a merge later in the
    call changes the ids of items processed before it).

    Speed: one call with 3,500 new items spread over 15 days (about 230 a day), on an
    in-memory store holding them, must finish in under 2 seconds. Comparing each new item with
    every member, or loading members from the database once per new item (or per member, or
    per comparison), is too slow. Load the members you need once, keep them in memory, and
    compare a new item only with members that share at least one token with it (a dict from
    token to members helps) and lie inside its window.
    """
    raise NotImplementedError
