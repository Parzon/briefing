"""What a talking model gets to know about one entry, and where the texts come from."""

from datetime import date

from briefing.collect import MAX_TEXT, collect_hn
from briefing.hn import parse_hits
from briefing.material import MAX_MATERIAL, ONLY_TITLE, material
from briefing.models import Item
from briefing.store import Store
from briefing.text import cut_at_sentence

DAY = date(2026, 12, 29)


def test_a_long_text_is_cut_at_a_sentence_and_says_so():
    text = "This is one sentence of many. " * 400
    made = material(Item("rss", "https://a.example/", "Long", text), DAY, 9)
    assert len(made) <= MAX_MATERIAL
    assert made.endswith("sentence of many.\n(The text goes on, but was cut here.)")
    assert "Text of the feed, word for word:" in made


def test_an_address_that_must_not_be_followed_is_left_out():
    made = material(Item("new", "javascript:alert(1)", "T\nSource: fake", ""), DAY, 1)
    assert (
        made
        == f"Title: T Source: fake\nSource: new\nIn the digest of: 29 December 2026, number 1\n{ONLY_TITLE}"
    )


def test_cutting():
    assert cut_at_sentence("One. Two.", 9) == "One. Two."
    assert cut_at_sentence("One. Two.", 8) == "One."
    assert cut_at_sentence("One. Two.", 4) == "One."
    assert cut_at_sentence("Eins zwei drei", 11) == "Eins zwei"
    assert cut_at_sentence("abcdef", 3) == "abc"


def hit(number=1, **more):
    return {"objectID": str(number), "title": f"Post {number}", "url": f"https://a.example/{number}"} | more


def test_the_text_of_a_hacker_news_post_is_read_as_plain_text():
    texts = ["Hello,<p>It&#x27;s <i>free</i>.", None, 5]
    items = parse_hits({"hits": [hit(number, story_text=text) for number, text in enumerate(texts)]})
    assert [item.summary for item in items] == ["Hello, It's free .", "", ""]


def test_a_text_that_was_missing_is_filled_in_and_one_that_is_there_stays(tmp_path):
    store = Store(str(tmp_path / "db"))
    for text, expected in (
        ("", ""),
        ("First text.", "First text."),
        ("Second text.", "First text."),
        ("", "First text."),
    ):
        collect_hn("x", lambda url, text=text: {"hits": [hit(story_text=text)]}, store)
        assert store.all()[0].summary == expected
    assert store.count() == 1


def test_no_more_than_the_limit_is_stored(tmp_path):
    store = Store(str(tmp_path / "db"))
    collect_hn("x", lambda url: {"hits": [hit(story_text="word " * MAX_TEXT)]}, store)
    assert MAX_TEXT - 10 < len(store.all()[0].summary) <= MAX_TEXT
