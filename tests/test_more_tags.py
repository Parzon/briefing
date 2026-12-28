import datetime
import sqlite3

from briefing.arxiv import parse_feed
from briefing.email_render import render_html, render_text
from briefing.models import Item
from briefing.store import Store

OLD_SCHEMA = """CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '', published TEXT, external_id TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 0, UNIQUE (source, url))"""


def test_old_database_built_here_is_upgraded_in_place(tmp_path):
    db = str(tmp_path / "legacy.sqlite")
    c = sqlite3.connect(db)
    c.execute(OLD_SCHEMA)
    for n in range(1, 4):
        c.execute(
            "INSERT INTO items (source, url, title, published, points) VALUES (?, ?, ?, ?, ?)",
            ("rss", f"https://l.example/{n}", f"Legacy {n}", f"2026-11-0{n}T00:00:00+00:00", n),
        )
    c.commit()
    c.close()
    s = Store(db)
    assert [(x.title, x.tags) for x in s.all()] == [("Legacy 3", ()), ("Legacy 2", ()), ("Legacy 1", ())]
    assert (
        s.add(Item(source="rss", url="https://l.example/2", title="Legacy 2", points=50, tags=("late",))) == 2
    )
    assert s.get(2).points == 50
    k = s.add(Item(source="rss", url="https://l.example/9", title="Fresh", tags=("a, b", "ünï", '"q"')))
    s.close()
    for _ in range(2):  # opening an already upgraded file must also work
        s = Store(db)
        assert s.count() == 4 and s.get(k).tags == ("a, b", "ünï", '"q"')
        s.close()


def test_categories_other_feed():
    feed = """<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><id>http://arxiv.org/abs/2701.00009v3</id><title>T</title><summary>s</summary>
      <category term="stat.ML"/><category term=""/><category/><category term="math.OC"/><category term="stat.ML"/></entry></feed>"""
    assert parse_feed(feed)[0].tags == ("stat.ML", "math.OC")


def e(title, tags, score):
    return {
        "item": Item(source="rss", url=f"https://r.example/{title}", title=title, tags=tags),
        "summary": "S",
        "reason": "R",
        "score": score,
    }


def test_text_for_mixed_entries():
    text = render_text(
        [e("A", ("x",), 1.0), e("B", (), 2.0), e("C", ("p", "q", "r"), 3.0)], datetime.date(2027, 1, 5)
    )
    lines = text.splitlines()
    assert (
        lines[2] == "1. A (rss, score 1.0) [x]"
        and lines[7] == "2. B (rss, score 2.0)"
        and lines[12] == "3. C (rss, score 3.0) [p, q, r]"
    )


def test_html_escapes_tags_and_keeps_structure():
    html = render_html([e("A", ("a&b", "<script>"), 1.0), e("B", (), 2.0)], datetime.date(2027, 1, 5))
    assert "[a&amp;b, &lt;script&gt;]" in html and "<script" not in html
    assert html.count("<li>") == 2 and html.count("[") == 1
