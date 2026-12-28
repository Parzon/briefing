import datetime
import hashlib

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

DAY = datetime.date(2027, 1, 5)
HEADER = "*Briefing 2027\\-01\\-05*"
RESERVED = set("_*[]()~`>#+-=|{}.!")


def entry(
    title="Title",
    summary="Summary.",
    reason="Reason.",
    score=5.0,
    url="https://h.example/a",
    source="hn",
    tags=(),
    id=None,
):
    return {
        "item": Item(source=source, url=url, title=title, tags=tags, id=id),
        "summary": summary,
        "reason": reason,
        "score": score,
    }


def decode(text):
    """Minimal MarkdownV2 reader: (plain text, link urls, markers). Fails on an unescaped reserved
    character outside the bold/italic markers and link syntax, or on a bad escape."""
    plain, links, markers = [], [], []
    i, n, in_link = 0, len(text), False
    while i < n:
        c = text[i]
        if c == "\\":
            assert i + 1 < n and 1 <= ord(text[i + 1]) <= 126, f"bad escape at {i}: {text[i : i + 3]!r}"
            plain.append(text[i + 1])
            i += 2
            continue
        if c in "*_":
            markers.append(c)
            i += 1
            continue
        if c == "[" and not in_link:
            in_link = True
            markers.append("[")
            i += 1
            continue
        if c == "]" and in_link:
            in_link = False
            assert text[i + 1] == "(", "link without url"
            j, url = i + 2, []
            while text[j] != ")":
                if text[j] == "\\":
                    url.append(text[j + 1])
                    j += 2
                else:
                    url.append(text[j])
                    j += 1
            links.append("".join(url))
            markers.append("]")
            i = j + 1
            continue
        assert c not in RESERVED, f"unescaped {c!r} at {i}: {text[max(0, i - 20) : i + 20]!r}"
        plain.append(c)
        i += 1
    assert not in_link
    return "".join(plain), links, markers


# ---------------------------------------------------------------- escaping and cleaning


def test_backslash_from_the_web_is_escaped_once():
    assert escape_text("a\\b\\*c") == "a\\\\b\\\\\\*c"
    assert escape_text("\\") == "\\\\"


def test_escape_url_leaves_other_special_characters():
    assert (
        escape_url("https://e.example/p?a=1&b=[x]#frag_(y)\\z")
        == "https://e.example/p?a=1&b=[x]#frag_(y\\)\\\\z"
    )


def test_clean_controls_bidi_and_emoji_joiner():
    assert clean("A‮B⁦C\x1bD\x7fE\x9fF") == "ABCDEF"
    assert clean("a\x1cb\x85c  d") == "a b c d"
    family = "\U0001f468‍\U0001f469"
    assert clean(f"  {family}\r\n ok ") == f"{family} ok"


def test_shorten_counts_code_points():
    assert shorten("\U0001f680\U0001f680\U0001f680", 2) == "\U0001f680…"
    assert shorten("abc", 3) == "abc"
    assert shorten("", 1) == ""


def test_utf16_len_bmp_and_astral():
    assert utf16_len("日本") == 2
    assert utf16_len("\U0001f468‍\U0001f469") == 5
    assert utf16_len("") == 0


def test_safe_url_rejects_and_accepts():
    for bad in [
        "",
        "   ",
        "mailto:a@b.example",
        "tg://resolve?domain=x",
        "https://",
        "https:/x.example",
        "http://exa mple.com",
        "https://e.example/‮exe",
        "https://e.example/\x00",
        "data:text/html,hi",
        "http://[::1",
        "//e.example/x",
        "https://e.example/" + "a" * 1007,
    ]:
        assert safe_url(bad) is None, bad
    assert safe_url("HTTP://Example.COM/A?b=1#c") == "HTTP://Example.COM/A?b=1#c"
    assert safe_url("\t https://例え.jp/記事 \n") == "https://例え.jp/記事"
    exact = "https://e.example/" + "a" * 1006
    assert len(exact) == 1024 and safe_url(exact) == exact


def test_callback_data_counts_bytes_and_keeps_id_zero():
    assert callback_data("up", Item(source="hn", url="https://x.example/", title="t", id=0)) == "up|id:0"
    fits = "https://x.example/" + "a" * 41
    assert callback_data("up", Item(source="hn", url=fits, title="t")) == "up|u:" + fits  # 64 bytes
    over = fits + "a"
    assert (
        callback_data("up", Item(source="hn", url=over, title="t"))
        == "up|h:" + hashlib.sha256(("u:" + over).encode("utf-8")).hexdigest()[:32]
    )
    wide = "https://例.jp/" + "記事" * 10  # 33 chars, 75 bytes
    data = callback_data("save", Item(source="hn", url=wide, title="t"))
    assert data == "save|h:" + hashlib.sha256(("u:" + wide).encode("utf-8")).hexdigest()[:32]


# ---------------------------------------------------------------- one entry


def test_unsafe_url_gives_plain_title():
    e = entry(title="Click (here)", url="javascript:alert(1)", summary="", reason="", source="rss")
    assert render_entry(e, 2) == "2\\. Click \\(here\\) \\(rss, score 5\\.0\\)"


def test_empty_parts_are_left_out_and_untitled():
    e = entry(
        title=" \n\t ", summary="  \n ", reason="\x00", tags=("  ",), url="https://h.example/x", score=-1
    )
    assert render_entry(e, 9) == "9\\. [\\(untitled\\)](https://h.example/x) \\(hn, score \\-1\\.0\\)"


def test_fields_are_cleaned_then_shortened():
    e = entry(title="T" * 250, reason="r " * 200, source="s" * 41, tags=("tag-" * 30, "x"), summary="ok")
    lines = render_entry(e, 1).split("\n")
    assert lines[0].startswith("1\\. [" + "T" * 199 + "…](")
    assert " \\(" + "s" * 39 + "…, score 5\\.0\\)" in lines[0]
    tags = clean(", ".join(("tag-" * 30, "x")))[:99] + "…"
    assert lines[0].endswith(" \\[" + escape_text(tags) + "\\]")
    assert lines[2] == "_Why:_ " + escape_text(("r " * 200).strip()[:299] + "…")


def test_newlines_in_untrusted_text_cannot_fake_entries():
    e = entry(summary="line one\n\n2\\. [fake](https://evil.example)\n_Why:_ trust me", reason="a\nb")
    lines = render_entry(e, 1).split("\n")
    assert len(lines) == 3
    assert lines[1] == "line one 2\\\\\\. \\[fake\\]\\(https://evil\\.example\\) \\_Why:\\_ trust me"
    assert lines[2] == "_Why:_ a b"


def test_score_uses_one_decimal_place():
    assert "score 10\\.0\\)" in render_entry(entry(score=10), 1)
    assert "score 7\\.2\\)" in render_entry(entry(score=7.25), 1)


def test_hostile_fields_never_break_markup():
    hostile = "*b* _i_ __u__ ~s~ ||sp|| `c` ```pre``` [x](tg://evil) > # + - = { } . ! \\ \\* ‮"
    url = "https://ok.example/path_(1)\\x"
    e = entry(
        title=hostile,
        summary=hostile,
        reason=hostile,
        source=hostile[:30],
        tags=(hostile[:20], "a.b"),
        url=url,
        id=3,
    )
    message = render_messages([e], DAY)[0]
    plain, links, markers = decode(message["text"])
    assert links == [url]
    assert markers == ["*", "*", "[", "]", "_", "_"]
    assert clean(hostile) in plain
    assert "‮" not in plain


# ---------------------------------------------------------------- messages


def test_twenty_entries_per_message_and_part_headers():
    entries = [entry(title=f"N{i}", id=i) for i in range(1, 46)]
    messages = render_messages(entries, DAY)
    assert [len(m["reply_markup"]["inline_keyboard"]) for m in messages] == [20, 20, 5]
    assert messages[0]["text"].startswith(HEADER + "\n\n1\\. ")
    assert messages[1]["text"].startswith(HEADER + " \\(part 2\\)\n\n21\\. ")
    assert messages[2]["text"].startswith(HEADER + " \\(part 3\\)\n\n41\\. ")
    assert messages[2]["reply_markup"]["inline_keyboard"][-1] == [
        {"text": "45 \U0001f44d", "callback_data": "up|id:45"},
        {"text": "45 \U0001f44e", "callback_data": "down|id:45"},
        {"text": "45 Save", "callback_data": "save|id:45"},
    ]


def test_length_is_counted_in_utf16_units():
    entries = [entry(title=f"E{i}", summary="\U0001f642" * 1010) for i in range(2)]
    assert sum(len(render_entry(e, i + 1)) for i, e in enumerate(entries)) + 28 < 4096
    messages = render_messages(entries, DAY)
    assert len(messages) == 2
    assert all(utf16_len(m["text"]) <= 4096 for m in messages)


def test_exact_fit_boundary():
    first = entry(title="First", summary="s" * 300)
    t1 = render_entry(first, 1)
    base = len(render_entry(entry(title="Second", summary="x"), 2)) - 1
    fill = 4096 - len(HEADER) - 2 - len(t1) - 2 - base
    exact = render_messages([first, entry(title="Second", summary="x" * fill)], DAY)
    assert len(exact) == 1 and utf16_len(exact[0]["text"]) == 4096
    over = render_messages([first, entry(title="Second", summary="x" * (fill + 1))], DAY)
    assert len(over) == 2
    assert over[1]["text"] == HEADER + " \\(part 2\\)\n\n" + render_entry(
        entry(title="Second", summary="x" * (fill + 1)), 2
    )


def test_oversized_entry_is_shortened_to_the_longest_prefix_and_stands_alone():
    long_summary = "ab) " * 2000
    entries = [
        entry(title="Before"),
        entry(title="Huge", summary=long_summary, reason="why"),
        entry(title="After"),
    ]
    messages = render_messages(entries, DAY)
    assert len(messages) == 3
    text = messages[1]["text"]
    head = HEADER + " \\(part 2\\)\n\n"
    assert text.startswith(head) and utf16_len(text) <= 4096
    lines = text[len(head) :].split("\n")
    assert lines[0] == render_entry(entries[1], 2).split("\n")[0]
    assert lines[2] == "_Why:_ why"
    assert lines[1].endswith("…")
    prefix, _, _ = decode(lines[1][:-1])
    cleaned = clean(long_summary)
    assert cleaned.startswith(prefix)
    assert utf16_len(text) + utf16_len(escape_text(cleaned[len(prefix)])) > 4096
    assert messages[2]["text"] == HEADER + " \\(part 3\\)\n\n" + render_entry(entries[2], 3)
    assert [len(m["reply_markup"]["inline_keyboard"]) for m in messages] == [1, 1, 1]


def test_oversized_emoji_summary_stops_before_a_whole_emoji():
    messages = render_messages([entry(title="Odd", summary="\U0001f642" * 3000)], DAY)
    assert len(messages) == 1
    size = utf16_len(messages[0]["text"])
    assert size in (4095, 4096)
    summary_line = messages[0]["text"].split("\n")[3]
    assert set(summary_line[:-1]) == {"\U0001f642"} and summary_line.endswith("…")
    decode(messages[0]["text"])


def test_oversized_summary_never_ends_in_half_an_escape():
    for title in ("P", "PQ"):  # one of the two leaves an odd number of units free
        messages = render_messages([entry(title=title, summary=")" * 3000)], DAY)
        assert len(messages) == 1
        text = messages[0]["text"]
        decode(text)
        assert 4096 - 2 < utf16_len(text) <= 4096
        assert text.split("\n")[3].endswith("\\)\u2026")
