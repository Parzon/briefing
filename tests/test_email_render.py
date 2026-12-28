import datetime
from pathlib import Path

from briefing.email_render import render_html, render_text, subject
from briefing.models import Item

DAY = datetime.date(2026, 12, 28)
ENTRIES = [
    {
        "item": Item(
            source="arxiv", url="https://arxiv.org/abs/2612.01234", title="Small Models, Strict Rules", id=1
        ),
        "summary": "A study of tool calling in small models.",
        "reason": "Direct match for small models.",
        "score": 8.5,
    },
    {
        "item": Item(source="hn", url="https://example.com/tutor", title="Show HN: A tiny tutor model", id=2),
        "summary": "A hobby project that distils a tutor.",
        "reason": "Tutoring and small models.",
        "score": 6.0,
    },
]


def test_subject():
    assert subject(DAY, 3) == "Briefing 2026-12-28: 3 items"
    assert subject(DAY, 1) == "Briefing 2026-12-28: 1 item"
    assert subject(DAY, 0) == "Briefing 2026-12-28: 0 items"


def test_text_matches_golden_file():
    expected = (Path(__file__).parent / "fixtures" / "digest_expected.txt").read_text()
    assert render_text(ENTRIES, DAY) == expected


def test_text_with_no_entries():
    assert render_text([], DAY) == "Briefing 2026-12-28\n\nNo items today.\n"


def test_html_structure():
    html = render_html(ENTRIES, DAY)
    assert "<h1>Briefing 2026-12-28</h1>" in html
    assert html.count("<ol>") == 1 and html.count("<li>") == 2
    assert '<a href="https://arxiv.org/abs/2612.01234">Small Models, Strict Rules</a>' in html
    assert "A hobby project that distils a tutor." in html
    assert "Tutoring and small models." in html


def test_html_escapes_untrusted_text():
    bad = [
        {
            "item": Item(
                source="rss", url='https://e.example/?q="x"&y=<z>', title='<b>Bold</b> & "quoted"', id=3
            ),
            "summary": "<script>alert(1)</script>",
            "reason": "<img src=x onerror=alert(1)>",
            "score": 1.0,
        }
    ]
    html = render_html(bad, DAY)
    assert "<script" not in html and "<img" not in html and "<b>" not in html
    assert "&lt;b&gt;Bold&lt;/b&gt; &amp; &quot;quoted&quot;" in html
    assert 'href="https://e.example/?q=&quot;x&quot;&amp;y=&lt;z&gt;"' in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_html_with_no_entries():
    html = render_html([], DAY)
    assert "No items today." in html and "<ol>" not in html
