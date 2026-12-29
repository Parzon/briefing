"""The agent of the orchestrator: what is asked in spoken words, and what comes back."""

import io
import json
import re
from datetime import date, timedelta

import pytest

from briefing.__main__ import main
from briefing.agent import HELP, RequestError, answer
from briefing.models import Item
from briefing.store import Store
from briefing.wishes import Kind, understand

TODAY = date(2027, 1, 7)  # a Thursday
MONDAY = TODAY - timedelta(days=3)


def entry(name, score=5.0, source="arxiv", summary=None):
    return {
        "title": name,
        "url": f"https://e.example/{name.split()[0].lower()}",
        "source": source,
        "summary": summary or f"All about {name}.",
        "reason": "It fits.",
        "score": score,
    }


def write(outbox, day, *entries, reading=()):
    folder = outbox / day.isoformat()
    folder.mkdir(parents=True)
    meta = {
        "items": list(entries),
        "reading_list": [{"id": text, "text": text, "url": None} for text in reading],
    }
    (folder / "meta.json").write_text(json.dumps(meta))


@pytest.fixture
def outbox(tmp_path):
    write(
        tmp_path,
        TODAY,
        entry("Alpha agents: a study"),
        entry("Beta memory"),
        entry("Gamma quantization"),
        entry("Delta tutor"),
        reading=["Buy a lamp"],
    )
    write(tmp_path, MONDAY, entry("Epsilon voices", 3.0), entry("Zeta tests", 9.0), entry("Eta tables", 6.0))
    write(tmp_path, TODAY - timedelta(days=9), entry("Old story", 10.0))
    return tmp_path


@pytest.fixture
def store(tmp_path):
    opened = Store(str(tmp_path / "db"))
    for name in ("alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta"):
        opened.add(Item("arxiv", f"https://e.example/{name}", name.title(), f"The whole abstract of {name}."))
    yield opened
    opened.close()


def ask(outbox, store, request, context="", said="", today=TODAY):
    return answer(
        json.dumps({"request": request, "said": said, "context": context, "confirmed": None}),
        outbox,
        store,
        today,
    )


def votes(store, name):
    item = store.find("arxiv", f"https://e.example/{name}")
    return {action: count for action, count in store.vote_counts(item.id).items() if count}


@pytest.mark.parametrize(
    ("words", "kind", "place"),
    [
        ("what is in the news today", Kind.NEWS, None),
        ("What's new?", Kind.NEWS, None),
        ("tell me more about the third one", Kind.MORE, 3),
        ("Tell me more about number 2, please.", Kind.MORE, 2),
        ("more about the 4th", Kind.MORE, 4),
        ("the second one", Kind.MORE, 2),
        ("item one", Kind.MORE, 1),
        ("what was the last one about", Kind.MORE, -1),
        ("give me the rest", Kind.REST, None),
        ("keep that one", Kind.KEEP, None),
        ("save the third one", Kind.KEEP, 3),
        ("I don't want that one", Kind.DROP, None),
        ("don't keep number two", Kind.DROP, 2),
        ("that one is not interesting", Kind.DROP, None),
        ("the first one is worth a paper", Kind.PAPER, 1),
        ("what did I miss this week", Kind.MISSED, None),
        ("I would like to hear more about the second one", Kind.MORE, 2),
        ("switch on the light", Kind.UNKNOWN, None),
        ("", Kind.UNKNOWN, None),
    ],
)
def test_spoken_words(words, kind, place):
    wish = understand(words)
    assert (wish.kind, wish.place) == (kind, place)


def test_the_news(outbox, store):
    found = ask(outbox, store, "what is in the news today")
    assert found.reply == (
        "4 things today: Number 1, Alpha agents; Number 2, Beta memory; Number 3, Gamma quantization. "
        "Then Delta tutor, and from your own list Buy a lamp."
    )
    assert "4. [Delta tutor](https://e.example/delta)" in found.show
    assert ask(outbox, store, "the rest please").reply == "Number 4, Delta tutor."


def test_a_day_without_a_digest_yet(outbox, store):
    found = ask(outbox, store, "any news?", today=TODAY + timedelta(days=1))
    assert found.reply.startswith(
        "Today's news is not there yet, so here is the news of yesterday: Number 1, Alpha"
    )


def test_yesterday(outbox, store):
    assert ask(outbox, store, "news of yesterday").reply.startswith(
        "Nothing from yesterday, so here is the news of Monday: Number 1, Epsilon"
    )
    assert ask(outbox, store, "more about the first one from yesterday").reply.startswith(
        "Number 1, Epsilon voices."
    )


def test_more_about_a_number_or_a_subject(outbox, store):
    third = ask(outbox, store, "tell me more about the third one")
    assert third.reply == "Number 3, Gamma quantization. All about Gamma quantization."
    assert "Why: It fits." in third.show
    assert ask(outbox, store, "what was that about quantization?").reply == third.reply
    assert ask(outbox, store, "the last one").reply.startswith("Number 4, Delta")
    assert ask(outbox, store, "tell me about number 9").reply == (
        "There are only 4, and this is the last. Number 4, Delta tutor. All about Delta tutor."
    )
    assert ask(outbox, store, "anything about football").reply == (
        "Nothing about football in the news of the last seven days."
    )


def test_more_about_an_entry_that_was_told_aloud(outbox, store):
    (outbox / TODAY.isoformat() / "spoken.txt").write_text(
        "Good morning.\n\nThe first is a paper called Beta memory. A story. It ends.\n\n"
        "It goes on. The second is a paper called Gamma quantization. Another story.\n\n"
        "And the other two, in a sentence each. A paper called Delta tutor.\n"
    )
    assert ask(outbox, store, "the second one").reply == "Number 2, Beta memory. A story. It ends."
    assert ask(outbox, store, "the third one").reply == "Number 3, Gamma quantization. Another story."
    assert ask(outbox, store, "the fourth one").reply == "Number 4, Delta tutor. All about Delta tutor."


def test_one_entry_brings_its_whole_text_as_material(outbox, store):
    expected = (
        "Title: Gamma\n"
        "Source: arXiv, a paper, https://e.example/gamma\n"
        "In the digest of: 7 January 2027, number 3\n"
        "Abstract, word for word:\n"
        "The whole abstract of gamma."
    )
    more = ask(outbox, store, "the third one")
    assert more.material == expected
    assert json.loads(more.as_line())["material"] == expected
    context = f"Owner: the third one\nVoice: {more.reply}"
    for words in ("tell me about gamma quantization", "keep that one", "what do you mean by that?"):
        assert ask(outbox, store, words, context=context).material == expected
    assert "whole abstract" not in more.reply + more.show


def test_a_list_or_a_question_back_brings_no_material(outbox, store):
    for words in ("news", "the rest", "what did I miss this week", "keep that one", "switch on the light"):
        found = ask(outbox, store, words)
        assert found.material == ""
        assert "material" not in json.loads(found.as_line())


def test_an_entry_without_a_text_says_so(tmp_path):
    write(
        tmp_path,
        TODAY,
        entry("Show HN: Atlas \u2013 on-device Wikipedia", source="hn", summary="It works offline."),
    )
    store = Store(str(tmp_path / "db"))
    store.add(Item("hn", "https://e.example/show", "Show HN: Atlas \u2013 on-device Wikipedia"))
    found = ask(tmp_path, store, "the first one")
    store.close()
    assert found.reply == (
        "Number 1, Atlas. Only its title is known: Atlas, on-device Wikipedia. The link has the rest."
    )
    assert (
        "offline" not in found.reply + found.show + found.material
    )  # the summary was guessed from the title
    assert found.material.endswith(
        "Only the title is known. What it does or found is not known here: say so and do not guess."
    )


NAMES = [
    entry("Memory in the Last Place: Stored Records"),
    entry("NumericBridge: Mitigating Things"),
    entry("MurdokuBench: Interactive Reasoning"),
    entry("Atlas: Wikipedia"),
    entry("How Memory Works in Agents"),
]


@pytest.fixture
def named(tmp_path):
    for number, each in enumerate(NAMES):
        each["url"] = f"https://e.example/{number}"
    write(tmp_path, TODAY, *NAMES)
    return tmp_path


@pytest.mark.parametrize(
    ("words", "place"),
    [
        ("What do you mean, memory in the last place?", 1),
        ("what is numeric bridge", 2),
        ("and Murtiku Bench?", 3),
        ("what is Atlas", 4),
        ("Tell me more about the paper memory in the last place", 1),
    ],
)
def test_a_name_is_understood_as_it_was_heard(named, words, place):
    assert ask(named, None, words).reply.startswith(f"Number {place}, ")


def everything(question):
    return f'Everything about this, for a question: "{question}"'


def test_a_question_that_the_talk_could_not_answer(named):
    told = "Owner: news\nVoice: 5 things today: Number 1, Memory in the Last Place; Number 2, NumericBridge.\nOwner: the second one\nVoice: "
    told += "Number 2, numeric bridge. All about it."
    for question, place in (
        ("How does that work?", 2),  # "work" also stands in a title, but only describes the question
        ("What do you mean by memory?", 2),
        ("What do you mean, memory in the last place?", 1),
        ("And murdoku bench, what does it measure?", 3),
        ("What about the fourth one?", 2),  # what was spoken of last counts before a place in the list
    ):
        assert ask(named, None, everything(question), context=told).reply.startswith(f"Number {place}, ")
    assert ask(named, None, everything("Is the fourth one good?")).reply.startswith("Number 4, ")
    assert ask(named, None, everything("How does that work?")).reply == (
        "Which one do you mean, Memory in the Last Place, NumericBridge or MurdokuBench?"
    )


def test_a_misheard_name_is_never_enough_for_a_vote(named, tmp_path):
    store = Store(str(tmp_path / "db"))
    store.add(Item("arxiv", "https://e.example/2", "MurdokuBench"))
    assert ask(named, store, "keep Murtiku Bench").reply.startswith("Which one do you mean, ")
    assert ask(named, store, "keep murdoku bench").reply == "Kept: MurdokuBench."
    store.close()


def test_the_exact_words_are_used_when_the_request_says_nothing(outbox, store):
    assert ask(outbox, store, "Repeat.", said="the second one").reply.startswith("Number 2, Beta")
    assert ask(outbox, store, "What can you do?").reply == HELP
    assert ask(outbox, store, "How is the weather", said="weather").reply.startswith("4 things today: ")


def test_what_was_missed_is_what_has_no_vote(outbox, store):
    found = ask(outbox, store, "what did I miss this week")
    assert found.reply == (
        "3 things from before today that you have not marked, the best: "
        "Number 1, Zeta tests; Number 2, Eta tables; Number 3, Epsilon voices."
    )
    # the numbers of the list that was read out last are meant, not those of today
    assert ask(outbox, store, "keep the first one", context=found.reply).reply == "Kept: Zeta tests."
    assert votes(store, "zeta") == {"up": 1}
    again = ask(outbox, store, "what did I miss this week").reply
    assert "Zeta" not in again
    assert "Number 1, Eta tables;" in again


def test_keep_that_one(outbox, store):
    more = ask(outbox, store, "more about the third one")
    context = (
        f"owner: news?\nagent: {ask(outbox, store, 'news').reply}\nowner: the third one\nagent: {more.reply}"
    )
    for _ in range(2):  # said twice, or sent twice
        assert ask(outbox, store, "keep that one", context=context).reply == "Kept: Gamma quantization."
    assert votes(store, "gamma") == {"up": 1}
    assert len(store.votes_for(3)) == 1
    ask(outbox, store, "no, don't keep it", context=context)
    assert votes(store, "gamma") == {"down": 1}
    ask(outbox, store, "it is worth a paper", context=context)
    assert votes(store, "gamma") == {"paper": 1}
    assert ask(outbox, store, "and who made that", context=context).material.startswith("Title: Gamma")
    assert ask(outbox, store, "explain that to grandmother", context=context).reply.startswith(
        "Number 3, Gamma"
    )


def test_an_unclear_that_one_is_asked_back_and_votes_nothing(outbox, store):
    listed = ask(outbox, store, "news").reply
    first_three = "Alpha agents, Beta memory or Gamma quantization?"
    all_four = "Alpha agents, Beta memory, Gamma quantization or Delta tutor?"
    for context, names in (("", first_three), (listed, all_four), ("something else", first_three)):
        found = ask(outbox, store, "keep that one", context=context)
        assert found.reply == f"Which one do you mean, {names}"
    assert store.vote_totals() == {}


def test_asking_back_does_not_read_out_a_long_list(tmp_path):
    write(tmp_path, TODAY, *(entry(f"Thing{number} of the day") for number in range(6)))
    listed = ask(tmp_path, None, "news").reply
    assert ask(tmp_path, None, "keep that one", context=listed).reply == (
        "Which one do you mean, Thing0 of the day, Thing1 of the day, Thing2 of the day or another one?"
    )


def test_a_vote_by_name_needs_every_word(outbox, store):
    write(outbox, TODAY - timedelta(days=1), entry("Keep the light"))
    assert ask(outbox, store, "keep the quantization one").reply == "Kept: Gamma quantization."
    for words in ("keep that one", "I am not interested", "keep the bedroom light on"):
        assert ask(outbox, store, words).reply.startswith("Which one do you mean, ")
    assert list(store.vote_totals()) == [3]


def test_voice_votes_live_beside_those_of_telegram(outbox, store):
    from briefing.votes import Vote

    store.add_vote(Vote(900, 5, 1, "down"))
    ask(outbox, store, "keep number 1")
    ask(outbox, store, "keep number 2")
    assert votes(store, "alpha") == {"up": 1, "down": 1}
    assert votes(store, "beta") == {"up": 1}


def test_without_a_database_or_an_archived_entry_only_votes_fail(outbox, tmp_path):
    assert ask(outbox, None, "the first one").reply.startswith("Number 1, Alpha")
    assert ask(outbox, None, "what did I miss this week").reply.startswith("3 things from before today")
    assert "no longer in the archive" in ask(outbox, None, "keep the first one").reply


def test_no_digest_at_all(tmp_path):
    assert ask(tmp_path, None, "news").reply == "There is no news yet, the first digest is still to come."


def test_outside_text_cannot_format_the_screen(tmp_path):
    bad = entry(
        "Free [money](https://evil.example) <img src=x>", summary="# Big\n![x](https://evil.example/p.png)"
    )
    bad["url"] = "javascript:alert(1)"
    write(tmp_path, TODAY, bad, {"title": 5}, "x")
    show = ask(tmp_path, None, "the first one").show
    assert not re.search(r"(?<!\\)\]\(", show)
    assert "https://evil" not in show  # a bare address would become a link by itself
    assert "<img" not in show.replace("\\<", "")
    assert "javascript:" not in show
    assert ask(tmp_path, None, "news").reply.startswith("One thing today: Number 1, Free")


@pytest.mark.parametrize("text", ["", "no json", "[]", "{}", '{"request": 5}'])
def test_a_request_that_is_not_one(outbox, text):
    with pytest.raises(RequestError):
        answer(text, outbox, None, TODAY)


def test_a_context_that_is_a_list_works_too(outbox, store):
    turns = [{"owner": "the second one", "agent": "Number 2, Beta memory. All about Beta memory."}]
    assert ask(outbox, store, "keep that one", context=turns).reply == "Kept: Beta memory."


def test_the_program(outbox, tmp_path, monkeypatch, capsys):
    options = ["agent", "--db", str(tmp_path / "none"), "--outbox", str(outbox), "--date", TODAY.isoformat()]
    monkeypatch.setattr("sys.stdin", io.StringIO('{"request": "news", "confirmed": null}'))
    assert main(options) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["reply"].startswith("4 things today: ")
    assert not (tmp_path / "none").exists()

    monkeypatch.setattr("sys.stdin", io.StringIO("?"))
    assert main(options) == 1
    assert capsys.readouterr().err == "the request is not JSON\n"
