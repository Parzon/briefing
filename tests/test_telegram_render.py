import datetime

from briefing.models import Item
from briefing.telegram_render import (
    callback_data,
    clean,
    escape_text,
    escape_url,
    render_entry,
    render_messages,
    safe_url,
    shorten,
    utf16_len,
)

DAY = datetime.date(2026, 12, 28)
ENTRY = {
    "item": Item(
        source="arxiv",
        url="https://arxiv.org/abs/2612.01234",
        title="Small Models, Strict Rules (v2)",
        tags=("cs.CL", "cs.LG"),
        id=1,
    ),
    "summary": "A study of tool calling in small models.",
    "reason": "Direct match for small models.",
    "score": 8.5,
}


def test_escape_text_escapes_every_special_character_once():
    assert escape_text("_*[]()~`>#+-=|{}.!") == "\\_\\*\\[\\]\\(\\)\\~\\`\\>\\#\\+\\-\\=\\|\\{\\}\\.\\!"
    assert escape_text("v1.2 (beta)!") == "v1\\.2 \\(beta\\)\\!"
    assert escape_text("plain words, café & <b> 50% @me") == "plain words, café & <b\\> 50% @me"


def test_escape_url_only_touches_closing_paren_and_backslash():
    assert escape_url("https://e.example/a_(b)*c") == "https://e.example/a_(b\\)*c"


def test_clean_and_shorten():
    assert clean("  Big\n\tnews\x00!  ") == "Big news!"
    assert shorten("abcdef", 4) == "abc…"
    assert shorten("abcd", 4) == "abcd"


def test_utf16_length_counts_emoji_twice():
    assert utf16_len("a\U0001f680") == 3
    assert utf16_len("abc") == 3


def test_safe_url():
    assert safe_url("  https://example.com/x  ") == "https://example.com/x"
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("ftp://example.com/file") is None


def test_callback_data():
    item = Item(source="hn", url="https://x.example/", title="t", id=7)
    assert callback_data("up", item) == "up|id:7"
    assert (
        callback_data("save", Item(source="hn", url="https://x.example/p", title="t"))
        == "save|u:https://x.example/p"
    )
    long = Item(source="hn", url="https://x.example/" + "a" * 80, title="t")
    data = callback_data("down", long)
    assert data.startswith("down|h:") and len(data) == len("down|h:") + 32


def test_render_entry_layout():
    assert render_entry(ENTRY, 1) == (
        "1\\. [Small Models, Strict Rules \\(v2\\)](https://arxiv.org/abs/2612.01234)"
        " \\(arxiv, score 8\\.5\\) \\[cs\\.CL, cs\\.LG\\]\n"
        "A study of tool calling in small models\\.\n"
        "_Why:_ Direct match for small models\\."
    )


def test_untrusted_title_cannot_inject_markup():
    entry = {
        "item": Item(source="rss", url="https://e.example/(x)", title="*bold* [link](https://evil.example)"),
        "summary": "",
        "reason": "",
        "score": 1.0,
    }
    assert render_entry(entry, 3) == (
        "3\\. [\\*bold\\* \\[link\\]\\(https://evil\\.example\\)](https://e.example/(x\\))"
        " \\(rss, score 1\\.0\\)"
    )


def test_one_message_with_keyboard():
    messages = render_messages([ENTRY], DAY)
    assert messages == [
        {
            "text": "*Briefing 2026\\-12\\-28*\n\n" + render_entry(ENTRY, 1),
            "parse_mode": "MarkdownV2",
            "reply_markup": {
                "inline_keyboard": [
                    [
                        {"text": "1 \U0001f44d", "callback_data": "up|id:1"},
                        {"text": "1 \U0001f44e", "callback_data": "down|id:1"},
                        {"text": "1 Save", "callback_data": "save|id:1"},
                    ]
                ]
            },
        }
    ]


def test_no_entries():
    assert render_messages([], DAY) == [
        {"text": "*Briefing 2026\\-12\\-28*\n\nNo items today\\.", "parse_mode": "MarkdownV2"}
    ]


def test_long_digest_is_split_without_splitting_entries():
    entries = [
        {
            "item": Item(source="hn", url=f"https://e.example/{i}", title=f"Story {i}", id=i),
            "summary": "lorem ipsum " * 60,
            "reason": "fits",
            "score": 5.0,
        }
        for i in range(1, 16)
    ]
    messages = render_messages(entries, DAY)
    assert len(messages) > 1
    seen = []
    for k, message in enumerate(messages, start=1):
        text = message["text"]
        assert utf16_len(text) <= 4096
        header = "*Briefing 2026\\-12\\-28*" + ("" if k == 1 else f" \\(part {k}\\)")
        assert text.startswith(header + "\n\n")
        blocks = text[len(header) + 2 :].split("\n\n")
        numbers = [row[0]["text"].split()[0] for row in message["reply_markup"]["inline_keyboard"]]
        assert [b.split("\\.")[0] for b in blocks] == numbers
        seen += numbers
    assert seen == [str(i) for i in range(1, 16)]
    assert "\n\n".join(t["text"].split("\n\n", 1)[1] for t in messages) == "\n\n".join(
        render_entry(e, i) for i, e in enumerate(entries, start=1)
    )
