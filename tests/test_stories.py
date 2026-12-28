import random
import time
from datetime import datetime, timedelta, timezone

import pytest

from briefing.models import Item
from briefing.stories import assign_stories, similarity
from briefing.store import Store

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)


def put(store, title, hours, source="rss"):
    item = Item(source=source, url=f"https://{source}.example/{len(title)}/{hours}/{title.replace(' ', '-')}",
                title=title, published=None if hours is None else T0 + timedelta(hours=hours))
    item.id = store.add(item)
    return item


def test_similarity():
    assert similarity("Gemma 4 released", "Gemma 4 is released today") == 0.6
    assert similarity("A b", "a B!") == 1.0
    assert similarity("", "") == 0.0
    assert similarity("one", "two") == 0.0


def test_similar_titles_share_a_story():
    s = Store()
    a = put(s, "Gemma 4 released", 0)
    b = put(s, "Rust 2.0 roadmap", 1)
    c = put(s, "Gemma 4 is released today", 5)
    assert assign_stories(s, [a, b, c]) == {a.id: 1, b.id: 2, c.id: 1}
    assert s.stories() == {1: [a.id, c.id], 2: [b.id]}
    assert s.story_of(c.id) == 1
    assert [x.title for x in s.story_items(1)] == ["Gemma 4 released", "Gemma 4 is released today"]


def test_items_are_processed_oldest_first():
    s = Store()
    late = put(s, "Gemma 4 is released today", 30)
    early = put(s, "Gemma 4 released", 2)
    other = put(s, "Rust 2.0 roadmap", 0)
    assert assign_stories(s, [late, early, other]) == {other.id: 1, early.id: 2, late.id: 2}


def test_only_members_inside_the_window_count():
    s = Store()
    a = put(s, "Gemma 4 released", 0)
    b = put(s, "Gemma 4 released", 4 * 24)        # four days later: a new story
    assign_stories(s, [a, b])
    assert s.story_of(a.id) == 1 and s.story_of(b.id) == 2


def test_an_item_linking_two_stories_merges_them_into_the_older():
    s = Store()
    a = put(s, "Gemma small models call tools", 0)
    b = put(s, "Gemma tutoring agents follow rules", 1)
    assert assign_stories(s, [a, b]) == {a.id: 1, b.id: 2}
    bridge = put(s, "Gemma small models call tools: tutoring agents follow rules", 20)
    # 5 of 9 tokens shared with a, 5 of 9 with b; a and b share only 1 of 9
    assert assign_stories(s, [bridge]) == {bridge.id: 1}
    assert s.stories() == {1: [a.id, b.id, bridge.id]}
    assert s.story_items(2) == []


def test_running_again_changes_nothing():
    s = Store()
    items = [put(s, "Gemma 4 released", 0), put(s, "Rust 2.0 roadmap", 1)]
    first = assign_stories(s, items)
    assert assign_stories(s, items + items) == first
    fresh = put(s, "Kotlin news", 3)
    assert assign_stories(s, [fresh]) == {fresh.id: 3}


def test_undated_items_are_skipped():
    s = Store()
    a = put(s, "Gemma 4 released", None)
    b = put(s, "Gemma 4 released", 1)
    assert assign_stories(s, [a, b]) == {b.id: 1}
    assert s.story_of(a.id) is None


def test_items_not_in_the_store_are_refused_without_changes():
    s = Store()
    a = put(s, "Gemma 4 released", 0)
    stranger = Item(source="rss", url="https://x.example/", title="Gemma 4", published=T0)
    with pytest.raises(ValueError):
        assign_stories(s, [a, stranger])
    assert s.story_of(a.id) is None and s.stories() == {}


def test_stories_continue_after_reopening(tmp_path):
    path = str(tmp_path / "b.sqlite")
    s = Store(path)
    a = put(s, "Gemma 4 released", 0)
    b = put(s, "Rust 2.0 roadmap", 1)
    assign_stories(s, [a, b])
    s.close()
    s = Store(path)
    c = put(s, "Gemma 4 released with tools", 30)
    d = put(s, "Zig 1.0 is out", 31)
    assert assign_stories(s, [c, d]) == {c.id: 1, d.id: 3}
    assert s.stories() == {1: [a.id, c.id], 2: [b.id], 3: [d.id]}


def test_three_thousand_five_hundred_items_in_one_call_is_fast():
    rnd = random.Random(11)
    vocab = [f"w{k}" for k in range(4000)]
    s = Store()
    items = []
    for n in range(3000):
        title = " ".join(rnd.sample(vocab, 8))
        items.append(put(s, title, n * 0.12))           # 15 days, 200 items a day
    for n in range(0, 3000, 6):                           # every 6th item gets a near copy one day later
        copy = items[n].title.split()
        copy[0] = "changed"
        items.append(put(s, " ".join(copy), n * 0.12 + 24))
    t0 = time.perf_counter()
    result = assign_stories(s, items)
    elapsed = time.perf_counter() - t0
    assert len(result) == len(items)
    assert len(s.stories()) == 3000
    assert elapsed < 2.0, f"too slow: {elapsed:.1f} s"
