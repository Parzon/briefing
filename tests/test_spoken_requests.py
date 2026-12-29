"""The ways in which people ask for the news, with what a recogniser makes of them. The lists are in two text files."""

import json
from datetime import date
from pathlib import Path

import pytest

from briefing.agent import HELP, answer
from briefing.models import Item
from briefing.store import Store

TODAY = date(2027, 1, 7)  # a Thursday
NEWS = [
    ("Memory in the Last Place: Stored Records", "A memory for coding agents."),
    ("NumericBridge: Mitigating Things", "Models on two chips."),
    ("Quiet Rooms", "Offices without noise."),
    ("Atlas: Wikipedia on a phone", "An offline wikipedia."),
    ("Teachers and Tutors", "A survey of tutoring by teachers."),
]
TOP = "Number 1, Memory in the Last Place; Number 2, NumericBridge; Number 3, Quiet Rooms. Then Atlas and Teachers and Tutors."
EXPECTED = {
    "today": f"5 things today: {TOP}",
    "yesterday": "One thing from yesterday: Number 1, Wednesday Story.",
    "monday": "One thing from Monday: Number 1, Monday Story.",
    "week": "7 things in 3 digests this week, the best: Number 1, ",
    "missed": "2 things from before today that you have not marked, the best: Number 1, ",
    "rest": "Number 4, Atlas; Number 5, Teachers and Tutors.",
    "help": HELP,
} | {str(place): f"Number {place}, " for place in range(1, 6)}
WITH_ONE_DIGEST = {
    "yesterday": f"Nothing from yesterday, so here is the news of today: {TOP}",
    "monday": f"Nothing from Monday, so here is the news of today: {TOP}",
    "week": f"Only today's so far: {TOP}",
    "missed": f"Only today's so far: {TOP}",
}


def requests(*without, names=("spoken_requests.txt", "spoken_requests_later.txt")):
    found = []
    for name in names:
        for line in (Path(__file__).parent / name).read_text(encoding="utf-8").splitlines():
            if not line.startswith(("#", *without)):
                found.append(tuple(line.split(" | ")))
    return found


def write(outbox, day, news):
    items = [
        {"title": title, "summary": text, "url": f"https://e.example/{day}/{number}", "source": "rss"}
        | {"reason": "r", "score": 9 - number}
        for number, (title, text) in enumerate(news)
    ]
    (outbox / day).mkdir(parents=True)
    (outbox / day / "meta.json").write_text(json.dumps({"items": items}))


@pytest.fixture(scope="module")
def one_digest(tmp_path_factory):
    outbox = tmp_path_factory.mktemp("one")
    write(outbox, "2027-01-07", NEWS)
    return outbox


@pytest.fixture(scope="module")
def three_digests(tmp_path_factory):
    outbox = tmp_path_factory.mktemp("three")
    write(outbox, "2027-01-07", NEWS)
    write(outbox, "2027-01-06", [("Wednesday Story", "x")])
    write(outbox, "2027-01-04", [("Monday Story", "x")])
    return outbox


def ask(outbox, words, context="", today=TODAY):
    message = {"request": words, "said": words, "context": context}
    return answer(json.dumps(message), outbox, None, today).reply


@pytest.mark.parametrize(("want", "words"), requests())
def test_everybody_gets_what_they_want(three_digests, one_digest, want, words):
    assert ask(three_digests, words).startswith(EXPECTED[want])
    assert ask(one_digest, words).startswith(WITH_ONE_DIGEST.get(want, EXPECTED[want]))


@pytest.mark.parametrize(("want", "words"), requests("help"))
def test_no_answer_explains_how_to_ask(three_digests, one_digest, want, words):
    for reply in (ask(three_digests, words), ask(one_digest, words)):
        assert not any(phrase in reply.lower() for phrase in ("ask ", "tell me", "say "))
        assert "Number " in reply


def test_a_morning_without_a_digest_yet(three_digests):
    friday = date(2027, 1, 8)
    assert ask(three_digests, "briefing please", today=friday) == (
        f"Today's news is not there yet, so here is the news of yesterday: {TOP}"
    )
    assert ask(three_digests, "the news of the week", today=friday).startswith("7 things in 3 digests")


def test_old_news_is_better_than_none(one_digest, tmp_path):
    later = date(2027, 1, 25)
    for words in ("any news", "what is the news this week", "what did I miss"):
        assert ask(one_digest, words, today=later) == (
            f"Today's news is not there yet, so here is the news of 7 January: {TOP}"
        )
    assert ask(tmp_path, "any news") == "There is no news yet, the first digest is still to come."


def test_a_day_with_nothing_new(tmp_path):
    write(tmp_path, "2027-01-07", [])
    for words in ("any news", "the second one", "keep number one", "tell me more"):
        assert "othing" in ask(tmp_path, words)


def test_a_number_that_is_too_high_gives_the_last_one(one_digest):
    assert ask(one_digest, "number nine").startswith(
        "There are only 5, and this is the last. Number 5, Teachers"
    )


def test_tell_me_more_goes_on_from_what_was_said(one_digest):
    news = f"Owner: news\nVoice: {ask(one_digest, 'news')}"
    assert ask(one_digest, "tell me more", context=news).startswith("Number 1, ")
    third = f"{news}\nOwner: the third one\nVoice: Number 3, Quiet Rooms. Offices without noise."
    for words in ("tell me more", "and why does that matter", "tell me more about it"):
        assert ask(one_digest, words, context=third).startswith("Number 3, ")


def test_what_is_not_in_the_news_is_said_plainly(one_digest):
    assert (
        ask(one_digest, "anything about football")
        == "Nothing about football in the news of the last seven days."
    )


TEN = ["Oak", "Birch", "Cedar", "Atlas", "Elm", "Fir", "Ginkgo", "Hazel", "Ivy", "Juniper"]
NUMBERS = ("spoken_numbers.txt", "spoken_later_numbers.txt")
OTHERS = ("spoken_for_others.txt", "spoken_later_others.txt")


@pytest.fixture(scope="module")
def ten(tmp_path_factory):
    outbox = tmp_path_factory.mktemp("ten")
    write(outbox, "2027-01-07", [(name, f"About {name}.") for name in TEN])
    store = Store(str(outbox / "db"))
    for number, name in enumerate(TEN):
        store.add(Item("rss", f"https://e.example/2027-01-07/{number}", name, f"The text on {name}."))
    yield outbox, store
    store.close()


def whole_answer(ten, words, context=""):
    outbox, store = ten
    return answer(json.dumps({"request": words, "said": words, "context": context}), outbox, store, TODAY)


@pytest.mark.parametrize(("want", "words"), requests(names=(*NUMBERS, *OTHERS)))
def test_misheard_numbers_and_questions_for_somebody_else(ten, want, words):
    found = whole_answer(ten, words)
    if want == "other":
        assert found.not_mine
        assert json.loads(found.as_line()) == {"reply": "That is not one for the news.", "not_mine": True}
    elif want == "today":
        assert found.reply.startswith("10 things today")
    else:
        name = TEN[int(want) - 1]
        assert found.reply.startswith(
            (f"Number {want}, {name}.", f"Kept: {name}.", f"Marked as not wanted: {name}.")
        )


@pytest.mark.parametrize(
    "words", ["no, then tell me the news", "no, for me the news", "number please, the news"]
)
def test_words_that_are_no_number(ten, words):
    assert whole_answer(ten, words).reply.startswith("10 things today")


def test_the_orchestrator_finds_the_end_of_the_list(ten):
    asked = [whole_answer(ten, f'Everything about this, for a question: "number {n}"') for n in range(1, 13)]
    assert [name in found.material for name, found in zip(TEN, asked, strict=False)] == [True] * 10
    assert [found.material for found in asked[10:]] == ["", ""]


def test_a_question_for_others_that_names_an_entry_is_ours(ten):
    assert whole_answer(ten, "play Atlas").reply.startswith("Number 4, ")
    assert not whole_answer(ten, 'Everything about this, for a question: "how warm is it"').not_mine
