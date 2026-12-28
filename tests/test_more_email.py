import datetime

from briefing.email_render import render_html, render_text, subject
from briefing.models import Item

DAY = datetime.date(2027, 1, 5)


def one(
    title="Only item", url="https://o.example/a", summary="Sum.", reason="Because.", score=7.26, source="rss"
):
    return {
        "item": Item(source=source, url=url, title=title, id=9),
        "summary": summary,
        "reason": reason,
        "score": score,
    }


def test_subject_other_day():
    assert subject(DAY, 12) == "Briefing 2027-01-05: 12 items"
    assert subject(DAY, 1) == "Briefing 2027-01-05: 1 item"


def test_single_entry_text_exact():
    assert render_text([one()], DAY) == (
        "Briefing 2027-01-05\n\n"
        "1. Only item (rss, score 7.3)\n"
        "   Sum.\n"
        "   Why: Because.\n"
        "   https://o.example/a\n"
    )


def test_three_entries_numbering_and_spacing():
    text = render_text(
        [one(title="A", score=3.04), one(title="B", score=10.0), one(title="C", score=0.0)], DAY
    )
    lines = text.split("\n")
    assert (
        lines[2] == "1. A (rss, score 3.0)"
        and lines[7] == "2. B (rss, score 10.0)"
        and lines[12] == "3. C (rss, score 0.0)"
    )
    assert lines[6] == "" and lines[11] == ""
    assert text.endswith("https://o.example/a\n") and not text.endswith("\n\n")


def test_html_escaping_other_inputs():
    html = render_html(
        [
            one(
                title="Tom & Jerry <3",
                url="https://o.example/?a=1&b=2",
                summary="5 > 3 && 2 < 4",
                reason='say "hi"',
                source="r&d",
            )
        ],
        DAY,
    )
    assert '<a href="https://o.example/?a=1&amp;b=2">Tom &amp; Jerry &lt;3</a>' in html
    assert "5 &gt; 3 &amp;&amp; 2 &lt; 4" in html
    assert "say &quot;hi&quot;" in html
    assert "r&amp;d" in html
    assert "<h1>Briefing 2027-01-05</h1>" in html
    assert html.count("<li>") == 1


def test_html_blocks_markup_from_every_field():
    html = render_html(
        [
            one(
                title="<iframe src=x>",
                summary="<style>*{display:none}</style>",
                reason='<a href="javascript:alert(1)" onclick="x()">c</a>',
                url="javascript:alert('x')",
            )
        ],
        DAY,
    ).lower()
    assert "<iframe" not in html and "<style" not in html and "<script" not in html
    assert html.count("<a ") == 1
    assert 'onclick="' not in html
