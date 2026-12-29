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

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from briefing.cluster import tokens
from briefing.models import Item
from briefing.store import Store

THRESHOLD = 0.5
WINDOW = timedelta(days=3)


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of the token sets of two titles, using briefing.cluster.tokens:
    len(A & B) / len(A | B). It is 0.0 when either title has no tokens.

    similarity("Gemma 4 released", "Gemma 4 is released today") == 0.6
    """
    a_tokens = tokens(a)
    b_tokens = tokens(b)
    if not a_tokens or not b_tokens:
        return 0.0
    return len(a_tokens & b_tokens) / len(a_tokens | b_tokens)


@dataclass(frozen=True)
class _DatedItem:
    item_id: int
    title: str
    published: datetime


def _tokens_match(item_tokens: frozenset[str], candidate_tokens: frozenset[str]) -> bool:
    if not item_tokens or not candidate_tokens:
        return False
    if (
        min(len(item_tokens), len(candidate_tokens)) / max(len(item_tokens), len(candidate_tokens))
        < THRESHOLD
    ):
        return False
    intersection = len(item_tokens & candidate_tokens)
    return intersection / (len(item_tokens) + len(candidate_tokens) - intersection) >= THRESHOLD


@dataclass
class _StoryState:
    assignments: dict[int, int]
    next_story_id: int
    story_members: dict[int, set[int]] = field(default_factory=dict)
    member_tokens: dict[int, frozenset[str]] = field(default_factory=dict)
    member_published: dict[int, datetime] = field(default_factory=dict)
    token_index: dict[str, list[int]] = field(default_factory=dict)

    def register_member(self, item_id: int, token_set: frozenset[str], published: datetime) -> None:
        self.member_tokens[item_id] = token_set
        self.member_published[item_id] = published
        for token in token_set:
            self.token_index.setdefault(token, []).append(item_id)

    def process(self, item: _DatedItem) -> None:
        if item.item_id in self.assignments:
            return
        item_tokens = tokens(item.title)
        matched = self._matched_story_ids(item, item_tokens)
        story_id = self._choose_story_id(matched)
        self.assignments[item.item_id] = story_id
        self.story_members.setdefault(story_id, set()).add(item.item_id)
        self.register_member(item.item_id, item_tokens, item.published)

    def _matched_story_ids(self, item: _DatedItem, item_tokens: frozenset[str]) -> set[int]:
        if not item_tokens:
            return set()
        matched: set[int] = set()
        for candidate_id in self._candidate_ids(item_tokens):
            if self._matches_candidate(item, item_tokens, candidate_id):
                matched.add(self.assignments[candidate_id])
        return matched

    def _candidate_ids(self, item_tokens: frozenset[str]) -> set[int]:
        candidates: set[int] = set()
        for token in item_tokens:
            posting = self.token_index.get(token)
            if posting:
                candidates.update(posting)
        return candidates

    def _matches_candidate(self, item: _DatedItem, item_tokens: frozenset[str], candidate_id: int) -> bool:
        candidate_published = self.member_published.get(candidate_id)
        if candidate_published is None:
            return False
        if abs(candidate_published - item.published) > WINDOW:
            return False
        candidate_tokens = self.member_tokens.get(candidate_id)
        if not candidate_tokens:
            return False
        return _tokens_match(item_tokens, candidate_tokens)

    def _choose_story_id(self, matched: set[int]) -> int:
        if not matched:
            story_id = self.next_story_id
            self.next_story_id += 1
            return story_id
        if len(matched) == 1:
            return next(iter(matched))
        return self._merge_stories(matched)

    def _merge_stories(self, matched: set[int]) -> int:
        story_id = min(matched)
        for other_story_id in matched:
            if other_story_id == story_id:
                continue
            for member_id in list(self.story_members.get(other_story_id, ())):
                self.assignments[member_id] = story_id
                self.story_members.setdefault(story_id, set()).add(member_id)
            self.story_members.pop(other_story_id, None)
        return story_id


def _db_items_by_id(store: Store) -> dict[int, Item]:
    db_by_id: dict[int, Item] = {}
    for item in store.all():
        if isinstance(item.id, int) and not isinstance(item.id, bool):
            db_by_id[item.id] = item
    return db_by_id


def _validate_items(items: list[Item], db_by_id: dict[int, Item]) -> None:
    for item in items:
        item_id = getattr(item, "id", None)
        if not isinstance(item_id, int) or isinstance(item_id, bool) or item_id not in db_by_id:
            raise ValueError(f"unknown item id: {item_id!r}")


def _validated_db_items(store: Store, items: list[Item]) -> dict[int, Item]:
    db_by_id = _db_items_by_id(store)
    _validate_items(items, db_by_id)
    return db_by_id


def _dated_items(items: list[Item]) -> list[_DatedItem]:
    dated_by_id: dict[int, _DatedItem] = {}
    for item in items:
        if item.published is None or not isinstance(item.id, int) or isinstance(item.id, bool):
            continue
        if item.id not in dated_by_id:
            dated_by_id[item.id] = _DatedItem(item_id=item.id, title=item.title, published=item.published)
    return sorted(dated_by_id.values(), key=lambda dated: (dated.published, dated.item_id))


def _initial_state(initial: dict[int, int], next_story_id: int, db_by_id: dict[int, Item]) -> _StoryState:
    state = _StoryState(assignments=dict(initial), next_story_id=next_story_id)
    for item_id, story_id in initial.items():
        state.story_members.setdefault(story_id, set()).add(item_id)
        db_item = db_by_id.get(item_id)
        if db_item is not None and db_item.published is not None:
            state.register_member(item_id, tokens(db_item.title), db_item.published)
    return state


def _persist_changes(
    store: Store, initial: dict[int, int], initial_next_story_id: int, state: _StoryState
) -> None:
    changed = {
        item_id: story_id
        for item_id, story_id in state.assignments.items()
        if initial.get(item_id) != story_id
    }
    if changed or state.next_story_id != initial_next_story_id:
        store.set_story_assignments(
            changed,
            next_story_id=state.next_story_id if state.next_story_id != initial_next_story_id else None,
        )


def assign_stories(store: Store, items: Iterable[Item]) -> dict[int, int]:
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
    item_list = list(items)
    db_by_id = _validated_db_items(store, item_list)
    dated = _dated_items(item_list)
    if not dated:
        return {}
    initial = store.story_assignments()
    initial_next_story_id = store.next_story_id()
    state = _initial_state(initial, initial_next_story_id, db_by_id)
    for dated_item in dated:
        state.process(dated_item)
    _persist_changes(store, initial, initial_next_story_id, state)
    return {dated_item.item_id: state.assignments[dated_item.item_id] for dated_item in dated}
