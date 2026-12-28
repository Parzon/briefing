import random
import sqlite3
import time
from datetime import UTC, datetime, timedelta

import pytest

from briefing.models import Item
from briefing.store import Store
from briefing.stories import THRESHOLD, WINDOW, assign_stories, similarity

D0 = datetime(2026, 11, 2, 0, 0, tzinfo=UTC)
_n = [0]


def add(store, title, when, source="hn"):
    _n[0] += 1
    item = Item(source=source, url=f"https://h.example/{_n[0]}", title=title, published=when)
    item.id = store.add(item)
    return item


def day(d, h=0, m=0, s=0):
    return D0 + timedelta(days=d, hours=h, minutes=m, seconds=s)


def test_constants_and_similarity():
    assert THRESHOLD == 0.5 and timedelta(days=3) == WINDOW
    assert similarity("Rust, Rust and RUST", "rust") == 0.5
    assert similarity("alpha beta gamma", "alpha beta delta") == 0.5
    assert similarity("x-y_z", "x y z") == 1.0  # "_" separates tokens too
    assert similarity("a b c d", "a b") == 0.5
    assert similarity("!!!", "!!!") == 0.0
    assert similarity("word", "") == 0.0


def test_threshold_is_inclusive():
    s = Store()
    a = add(s, "alpha beta gamma", day(0))
    b = add(s, "alpha beta delta", day(0, 1))  # exactly 0.5
    c = add(s, "alpha epsilon zeta eta", day(0, 2))  # 1/6 with a, 1/6 with b
    assert assign_stories(s, [a, b, c]) == {a.id: 1, b.id: 1, c.id: 2}


def test_window_edges_use_exact_times_not_dates():
    s = Store()
    a = add(s, "quantum chips ship", day(0, 0))
    b = add(s, "quantum chips ship", day(3, 0))  # exactly 3 days: joins
    c = add(s, "solar sails tested", day(0, 23, 59))
    d = add(s, "solar sails tested", day(3, 23, 58))  # 2 days 23:59 later, dates 3 apart: joins
    e = add(s, "ocean drones mapped", day(10, 0))
    f = add(s, "ocean drones mapped", day(13, 0, 0, 1))  # 3 days and 1 second: new story
    g = add(s, "fusion record broken", day(20, 0, 0))
    h = add(s, "fusion record broken", day(23, 23, 0))  # dates 3 apart, but 3 days 23 hours: new story
    out = assign_stories(s, [a, b, c, d, e, f, g, h])
    assert out[b.id] == out[a.id]
    assert out[d.id] == out[c.id]
    assert out[f.id] != out[e.id]
    assert out[h.id] != out[g.id]
    assert sorted(set(out.values())) == [1, 2, 3, 4, 5, 6]


def test_late_item_matches_newer_members_in_a_later_call():
    s = Store()
    newer = add(s, "chip export rules tightened", day(5))
    assign_stories(s, [newer])
    older = add(s, "chip export rules tightened again", day(3))  # arrives late, 2 days before
    assert assign_stories(s, [older]) == {older.id: 1}
    assert [x.id for x in s.story_items(1)] == [older.id, newer.id]


def test_ties_in_time_are_broken_by_id():
    s = Store()
    first = add(s, "lunar base plans", day(1))
    second = add(s, "deep sea cables cut", day(1))
    assert assign_stories(s, [second, first]) == {first.id: 1, second.id: 2}


def test_merge_keeps_the_smallest_id_and_moves_far_members():
    s = Store()
    p = add(s, "satellite launch delayed", day(6))
    assert assign_stories(s, [p]) == {p.id: 1}
    q = add(s, "wheat crop fails", day(0))
    q2 = add(s, "Wheat crop fails!", day(2, 21))
    assert assign_stories(s, [q, q2]) == {q.id: 2, q2.id: 2}
    bridge = add(s, "satellite launch delayed; wheat crop fails", day(5))
    assert similarity(bridge.title, p.title) >= 0.5 and similarity(bridge.title, q2.title) >= 0.5
    assert day(5) - day(0) > WINDOW  # q itself is outside the window
    assert assign_stories(s, [bridge]) == {bridge.id: 1}
    assert s.stories() == {1: sorted([p.id, q.id, q2.id, bridge.id])}
    assert s.story_of(q.id) == 1
    assert s.story_items(2) == []


def test_three_stories_merge_into_the_oldest_and_ids_are_never_reused(tmp_path):
    path = str(tmp_path / "s.sqlite")
    s = Store(path)
    a = add(s, "red apples", day(0))
    b = add(s, "green pears", day(0, 1))
    c = add(s, "blue plums", day(0, 2))
    assert assign_stories(s, [a, b, c]) == {a.id: 1, b.id: 2, c.id: 3}
    link = add(s, "green pears blue plums", day(0, 3))  # 2 of 4 with b, 2 of 4 with c
    assert assign_stories(s, [link]) == {link.id: 2}
    assert s.stories() == {1: [a.id], 2: [b.id, c.id, link.id]}
    lone = add(s, "violet figs", day(1))
    assert assign_stories(s, [lone]) == {lone.id: 4}  # 3 was retired, and is not used again
    s.close()
    s = Store(path)
    again = add(s, "orange limes", day(1, 1))
    assert assign_stories(s, [again]) == {again.id: 5}
    assert s.story_items(3) == []
    assert list(s.stories()) == [1, 2, 4, 5]


def test_merge_in_the_same_call_changes_returned_ids():
    s = Store()
    a = add(s, "storm floods city", day(0))
    b = add(s, "power cut downtown", day(0, 1))
    c = add(s, "storm floods city power cut downtown", day(0, 2))  # 3/6 with a and 3/6 with b
    d = add(s, "power cut downtown again", day(0, 3))
    out = assign_stories(s, [d, c, b, a])
    assert out == {a.id: 1, b.id: 1, c.id: 1, d.id: 1}
    assert s.stories() == {1: [a.id, b.id, c.id, d.id]}
    e = add(s, "traffic jam", day(0, 4))
    assert assign_stories(s, [e]) == {e.id: 3}


def test_items_with_a_story_are_unchanged_and_reported():
    s = Store()
    a = add(s, "tax reform passes", day(0))
    b = add(s, "tax reform passes senate", day(1))
    assert assign_stories(s, [a]) == {a.id: 1}
    out = assign_stories(s, [b, a, b])
    assert out == {a.id: 1, b.id: 1}
    assert assign_stories(s, [a, b]) == {a.id: 1, b.id: 1}
    assert s.stories() == {1: [a.id, b.id]}
    c = add(s, "museum reopens", day(1))
    assert assign_stories(s, [c]) == {c.id: 2}


def test_titles_without_tokens_never_match():
    s = Store()
    a = add(s, "!!!", day(0))
    b = add(s, "!!!", day(0, 1))
    c = add(s, "", day(0, 2))
    assert assign_stories(s, [a, b, c]) == {a.id: 1, b.id: 2, c.id: 3}


def test_validation_happens_before_any_change():
    s = Store()
    good = add(s, "election results in", day(0))
    no_id = Item(source="hn", url="https://h.example/none", title="election results in", published=day(0))
    with pytest.raises(ValueError):
        assign_stories(s, [good, no_id])
    unknown = Item(source="hn", url="https://h.example/ghost", title="x", published=None, id=999)
    with pytest.raises(ValueError):
        assign_stories(s, [good, unknown])
    assert s.stories() == {} and s.story_of(good.id) is None
    assert assign_stories(s, [good]) == {good.id: 1}  # no ids were used up


def test_undated_items_and_empty_input():
    s = Store()
    assert assign_stories(s, []) == {}
    u = add(s, "mystery post", None)
    assert assign_stories(s, [u]) == {}
    assert s.stories() == {} and s.story_of(u.id) is None
    assert s.story_of(12345) is None


def test_story_items_order_and_fields():
    s = Store()
    late = add(s, "rail strike ends", day(2), source="rss")
    early = add(s, "rail strike begins", day(0))
    mid_a = add(s, "rail strike continues", day(1))
    mid_b = add(s, "rail strike continues today", day(1))
    assign_stories(s, [late, mid_b, early, mid_a])
    items = s.story_items(s.story_of(early.id))
    assert [x.id for x in items] == [early.id, mid_a.id, mid_b.id, late.id]
    assert items[-1].source == "rss" and items[-1].title == "rail strike ends"
    assert all(x.id is not None for x in items)
    assert s.story_items(42) == []


def test_upgrade_of_a_database_from_the_current_code(tmp_path):
    db = tmp_path / "old.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("""CREATE TABLE items (id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL,
        title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', published TEXT, external_id TEXT NOT NULL DEFAULT '',
        points INTEGER NOT NULL DEFAULT 0, tags TEXT NOT NULL DEFAULT '[]', UNIQUE (source, url))""")
    conn.execute(
        "INSERT INTO items VALUES (3, 'rss', 'https://o.example/3', 'old harbour bridge opens', 'x',"
        " '2026-11-01T08:00:00+00:00', '', 2, '[\"t\"]')"
    )
    conn.execute(
        "INSERT INTO items VALUES (8, 'rss', 'https://o.example/8', 'undated note', '', NULL, '', 0, '[]')"
    )
    conn.commit()
    conn.close()
    s = Store(str(db))
    assert s.count() == 2 and s.get(3).tags == ("t",) and s.get(3).points == 2
    old = s.get(3)
    new = add(s, "old harbour bridge opens to traffic", day(0))
    assert assign_stories(s, [old, new, s.get(8)]) == {3: 1, new.id: 1}
    s.close()
    again = Store(str(db))
    assert again.stories() == {1: [3, new.id]} and again.count() == 3


def test_big_batch_with_chains_and_merges_is_fast():
    rnd = random.Random(2027)
    vocab = [f"t{k}" for k in range(5000)]
    s = Store()
    items = []
    for n in range(2500):
        items.append(add(s, " ".join(rnd.sample(vocab, 9)), D0 + timedelta(minutes=n * 8.64)))  # 15 days
    for n in range(0, 2500, 3):  # near copies, some of them linking two stories
        words = items[n].title.split()
        words[-1] = "linked"  # 8 of 10 tokens shared with item n
        if n % 2 == 0:
            words = items[n].title.split() + items[n + 1].title.split()  # half of the tokens of each
        items.append(add(s, " ".join(words), items[n].published + timedelta(hours=7)))
    rnd.shuffle(items)
    t0 = time.perf_counter()
    out = assign_stories(s, items)
    elapsed = time.perf_counter() - t0
    assert len(out) == len(items)
    assert elapsed < 2.0, f"too slow: {elapsed:.1f} s"
    groups = s.stories()
    assert sum(len(m) for m in groups.values()) == len(items)
    assert set(out.values()) == set(groups)
    for story_id, members in groups.items():
        assert all(out[m] == story_id for m in members)


def oracle(calls):
    """A slow, plain model of the rules, used to check random cases."""
    story, info, next_id, results = {}, {}, 1, []
    for batch in calls:
        dated = {}
        for item in batch:
            if item.published is not None and item.id not in dated:
                dated[item.id] = item
        order = sorted(dated, key=lambda i: (dated[i].published, i))
        for i in order:
            if i in story:
                continue
            x = dated[i]
            matched = {
                story[m]
                for m in story
                if abs(info[m].published - x.published) <= WINDOW
                and similarity(x.title, info[m].title) >= 0.5
            }
            if matched:
                sid = min(matched)
                for m in story:
                    if story[m] in matched:
                        story[m] = sid
            else:
                sid, next_id = next_id, next_id + 1
            story[i], info[i] = sid, x
        results.append({i: story[i] for i in order})
    return results, story


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_random_cases_follow_the_rules(tmp_path, seed):
    rnd = random.Random(seed)
    words = ["ai", "chip", "law", "court", "model", "open", "rust", "gpu", "ban", "price", "rise", "fall"]
    path = str(tmp_path / "r.sqlite")
    s = Store(path)
    pool = []
    calls = []
    for _call in range(4):
        fresh = []
        for _ in range(45):
            title = " ".join(rnd.sample(words, rnd.randint(2, 5)))
            when = None if rnd.random() < 0.08 else D0 + timedelta(minutes=rnd.randrange(0, 14 * 24 * 60, 30))
            fresh.append(add(s, title, when))
        batch = fresh + rnd.sample(pool, min(len(pool), 10))
        rnd.shuffle(batch)
        pool.extend(fresh)
        calls.append(batch)
    expected_results, expected_story = oracle(calls)
    for k, batch in enumerate(calls):
        if k == 2:
            s.close()
            s = Store(path)
        assert assign_stories(s, batch) == expected_results[k]
    groups = {}
    for item_id, sid in expected_story.items():
        groups.setdefault(sid, []).append(item_id)
    assert s.stories() == {sid: sorted(m) for sid, m in sorted(groups.items())}
