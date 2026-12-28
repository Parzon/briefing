import datetime
import shutil
from pathlib import Path

from briefing.arxiv import parse_feed
from briefing.email_render import render_html, render_text
from briefing.models import Item
from briefing.store import Store

FIX = Path(__file__).parent / "fixtures"
DAY = datetime.date(2026, 12, 28)


def test_item_has_no_tags_by_default():
    assert Item(source="rss", url="https://x.example/", title="t").tags == ()


def test_arxiv_categories_become_tags():
    tagged, untagged = parse_feed((FIX / "arxiv_tags.xml").read_text())
    assert tagged.tags == ("cs.CL", "cs.LG")
    assert untagged.tags == ()


def test_store_keeps_tags():
    s = Store()
    i = s.add(
        Item(source="arxiv", url="https://arxiv.org/abs/2612.05555", title="t", tags=("cs.CL", "cs.LG"))
    )
    j = s.add(Item(source="rss", url="https://x.example/", title="u"))
    assert s.get(i).tags == ("cs.CL", "cs.LG")
    assert s.get(j).tags == ()
    assert [x.tags for x in s.all()] == [("cs.CL", "cs.LG"), ()]


def test_database_written_before_tags_existed_still_opens(tmp_path):
    db = tmp_path / "old.sqlite"
    shutil.copy(FIX / "old_schema.sqlite", db)
    s = Store(str(db))
    assert s.count() == 2
    old = sorted(s.all(), key=lambda x: x.title)
    assert [(x.title, x.points, x.tags) for x in old] == [("Old paper", 4, ()), ("Old post", 11, ())]
    new = s.add(
        Item(source="arxiv", url="https://arxiv.org/abs/2612.07777", title="New paper", tags=("cs.AI",))
    )
    assert s.get(new).tags == ("cs.AI",)
    s.close()
    again = Store(str(db))
    assert again.count() == 3 and again.get(new).tags == ("cs.AI",)


def entry(tags):
    return {
        "item": Item(source="arxiv", url="https://arxiv.org/abs/2612.05555", title="Tagged paper", tags=tags),
        "summary": "Sum.",
        "reason": "Why.",
        "score": 8.5,
    }


def test_text_shows_tags_after_the_score():
    assert (
        render_text([entry(("cs.CL", "cs.LG"))], DAY).splitlines()[2]
        == "1. Tagged paper (arxiv, score 8.5) [cs.CL, cs.LG]"
    )
    assert render_text([entry(())], DAY).splitlines()[2] == "1. Tagged paper (arxiv, score 8.5)"


def test_html_shows_escaped_tags():
    html = render_html([entry(("cs.CL", "<b>x</b>"))], DAY)
    assert "score 8.5) [cs.CL, &lt;b&gt;x&lt;/b&gt;]" in html
    assert "<b>" not in html
    assert "[" not in render_html([entry(())], DAY)
