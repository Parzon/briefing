"""A few words on each entry, made in the morning and told when somebody asks for the news."""

import json
from datetime import date

import pytest

from briefing.agent import answer
from briefing.edition import GISTS
from briefing.gist import gist_prompt, judge_gist
from briefing.models import Item
from briefing.store import Store

TODAY = date(2027, 1, 7)
ITEM = Item(
    "arxiv",
    "https://arxiv.org/abs/1",
    "Last Place: A Memory",
    "Coding agents retrieve records of earlier issues. We keep a record only if it passes the tests of 274 functions.",
)


def reply(words, evidence="keep a record only if it passes the tests"):
    return json.dumps({"words": words, "evidence": evidence})


def test_good_words():
    words = "a memory for coding agents that keeps only what passes the tests"
    assert judge_gist(reply(words), ITEM) == (words, [])
    assert judge_gist(reply(f"{words}."), ITEM) == (words, [])


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (reply("A memory that keeps what passes the tests"), "small letter"),
        (reply("last place, a memory that keeps what passes tests"), "repeats the name"),
        (reply("a memory. It keeps what passes the tests"), "one phrase"),
        (reply("a memory for agents; it keeps what passes the tests"), "one phrase"),
        (reply("it keeps a record that passes the tests"), "follow a name"),
        (reply("a memory of Google that keeps what passes the tests"), '"Google" is not in the item'),
        (reply("a memory for agents that keeps " + "really " * 9 + "good records"), "words, 14 are allowed"),
        (reply("a rule to keep a record only if it passes the tests"), "recited"),
        (reply("a memory that keeps what passes the tests", "it passes all tests"), "not copied"),
        (json.dumps({"words": "a memory"}), "not JSON"),
        (reply(""), "one phrase"),
        ("", "not JSON"),
    ],
)
def test_bad_words_are_refused_with_the_reason(bad, reason):
    assert reason in " | ".join(judge_gist(bad, ITEM)[1])


def test_the_prompt_marks_the_text_as_untrusted():
    prompt = gist_prompt(ITEM)
    assert prompt.index("untrusted") < prompt.index("\n<item>\n") < prompt.index("274 functions")


NAMES = ["Oak", "Birch", "Cedar", "Atlas", "Elm", "Fir", "Ginkgo", "Hazel"]


def write(outbox, gists, names=NAMES, reading=()):
    folder = outbox / TODAY.isoformat()
    folder.mkdir()
    items = [
        {"title": f"{name}: A Subtitle", "url": f"https://e.example/{name}", "source": "hn"}
        | {"summary": f"A guess about {name}.", "reason": "r", "score": 9.0}
        for name in names
    ]
    contents = {"items": items, "reading_list": [{"id": text, "text": text, "url": None} for text in reading]}
    (folder / "meta.json").write_text(json.dumps(contents))
    if gists is not None:
        (folder / GISTS).write_text(gists)


def all_gists():
    return json.dumps({f"https://e.example/{name}": f"a tree called {name.lower()}" for name in NAMES})


def ask(outbox, words, context="", store=None):
    return answer(json.dumps({"request": words, "said": words, "context": context}), outbox, store, TODAY)


def test_the_first_three_are_told_with_their_words_and_the_others_counted(tmp_path):
    write(tmp_path, all_gists(), reading=["Buy a lamp"])
    assert ask(tmp_path, "what is the news").reply == (
        "8 things today: Number 1, Oak, a tree called oak; Number 2, Birch, a tree called birch; "
        "Number 3, Cedar, a tree called cedar. And five more, and from your own list Buy a lamp."
    )


def test_the_others_come_when_asked_for_in_two_sentences(tmp_path):
    write(tmp_path, all_gists())
    assert ask(tmp_path, "the rest").reply == (
        "Number 4, Atlas, a tree called atlas; Number 5, Elm, a tree called elm; Number 6, Fir, a tree called fir. "
        "Number 7, Ginkgo, a tree called ginkgo; Number 8, Hazel, a tree called hazel."
    )


def test_the_week_and_the_screen_have_the_words_too(tmp_path):
    write(tmp_path, all_gists())
    found = ask(tmp_path, "the news of the week")
    assert found.reply.startswith("Only today's so far: Number 1, Oak, a tree called oak; ")
    assert "4. [Atlas: A Subtitle](https://e.example/Atlas): a tree called atlas" in found.show


def test_that_one_after_the_news_is_still_unclear(tmp_path):
    write(tmp_path, all_gists())
    listed = f"Voice: {ask(tmp_path, 'news').reply}"
    assert (
        ask(tmp_path, "keep that one", context=listed).reply == "Which one do you mean, Oak, Birch or Cedar?"
    )
    assert ask(tmp_path, "tell me more", context=listed).reply.startswith("Number 1, Oak. ")


@pytest.mark.parametrize("gists", [None, "", "[]", "no json", '{"https://e.example/Oak": 5}'])
def test_without_the_words_the_names_are_told(tmp_path, gists):
    write(tmp_path, gists, NAMES[:5])
    assert (
        ask(tmp_path, "news").reply
        == "5 things today: Number 1, Oak; Number 2, Birch; Number 3, Cedar. Then Atlas and Elm."
    )


def test_a_guess_from_a_title_is_not_shown_as_knowledge(tmp_path):
    write(tmp_path, None, NAMES[:2])
    store = Store(str(tmp_path / "db"))
    store.add(Item("hn", "https://e.example/Oak", "Oak"))
    store.add(Item("hn", "https://e.example/Birch", "Birch", "A real text."))
    show = ask(tmp_path, "news", store=store).show
    store.close()
    assert "1. [Oak: A Subtitle](https://e.example/Oak): only the title is known" in show
    assert "2. [Birch: A Subtitle](https://e.example/Birch): A guess about Birch." in show
