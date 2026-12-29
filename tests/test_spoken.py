"""The spoken edition: three are told, the rest is named, and the digest never waits for the voice."""

import json
import stat
import sys
import wave
from datetime import date

import pytest
from world import DAY, PAPERS, World, answer, meta, paper, papers

from briefing.__main__ import main
from briefing.models import Item
from briefing.runner import EXIT_ALREADY_WRITTEN, EXIT_OK, EXIT_PARTIAL
from briefing.spoken import write_script
from briefing.story import (
    EXAMPLE_DEBT,
    EXAMPLE_LOOP,
    ROUNDS,
    is_a_name,
    judge_bridge,
    judge_line,
    judge_story,
    line_prompt,
    story_prompt,
)

LONG = (
    "We test Qwen3.5-4B on 1,625 issues of three projects. A small memory of earlier repairs raises success from 24 to "
    "58.2 percent, and an account of losses keeps the agent from getting worse. Without the account a bad repair is "
    "copied again and again. We release the code, the memory and all runs of the agent."
)
STORY = {
    "what": "Coding agents forget what they repaired yesterday. Somebody gave one a small memory of its earlier repairs.",
    "surprising": "With the memory it solved almost 60 percent of the issues. "
    "But without a limit it copied one bad repair again and again.",
    "why": "If you let an agent learn from its own work, the bad lessons may matter more than the good ones. "
    "You could start with a rule for when to forget.",
    "evidence": "A small memory of earlier repairs raises success from 24 to 58.2 percent",
}
TOLD = " ".join(STORY[part] for part in ("what", "surprising", "why"))
ITEM = Item("arxiv", "https://arxiv.org/abs/1", "Last Place: A Memory for Agents", LONG)

VOICE = """#!{python}
import sys, wave
text = sys.stdin.read()
{behaviour}
with wave.open(sys.argv[sys.argv.index("--out") + 1], "wb") as sound:
    sound.setnchannels(1); sound.setsampwidth(2); sound.setframerate(100)
    sound.writeframes(b"\\0\\0" * 40 * len(text.split()))
"""


def story(**changed):
    return json.dumps(STORY | changed)


def line(text, evidence):
    return json.dumps({"line": text, "evidence": evidence})


@pytest.fixture
def voice(tmp_path):
    def make(behaviour=""):
        path = tmp_path / "voice"
        path.write_text(VOICE.format(python=sys.executable, behaviour=behaviour))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path)

    return make


def test_a_good_story_is_accepted():
    assert judge_story(story(), ITEM) == (TOLD, [])
    assert judge_story(f"```json\n{story()}\n```", ITEM) == (TOLD, [])


LOOP = Item(
    "arxiv",
    "https://arxiv.org/abs/2",
    "Looped Weights",
    "We ask the LLM to write one step into a block. On Maze-Hard, a written transformer with 20K weights solves 100% of "
    "the test mazes, yet gradient descent on the same architecture solves 0%.",
)
DEBT = Item(
    "rss",
    "https://b.example/2",
    "On Debt",
    "Telling an agent to restructure it is a prompt, it can run as a side quest and I can review the resulting work a few "
    "minutes later.",
)


@pytest.mark.parametrize(("example", "item"), [(EXAMPLE_LOOP, LOOP), (EXAMPLE_DEBT, DEBT)])
def test_the_examples_in_the_prompt_obey_the_rules(example, item):
    assert judge_story(json.dumps(example), item)[1] == []


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"surprising": STORY["surprising"].replace("almost 60", "almost 90")}, '"90" is not in the item'),
        ({"surprising": STORY["surprising"].replace("almost 60", "58.2")}, '"58.2" is not round'),
        ({"surprising": STORY["surprising"].replace("one bad", "three bad")}, "2 numbers"),
        ({"what": STORY["what"].replace("Somebody", "Google")}, '"Google" is not in the item'),
        ({"why": "It may help."}, "words, 60 to 80 are wanted"),
        ({"why": STORY["why"].replace("ones. You", "ones, and you")}, "words, 20 are allowed"),
        (
            {"why": STORY["why"].replace("good ones", "good ones, respectively")},
            '"respectively" only works in print',
        ),
        ({"what": STORY["what"].replace("a small", "a (small)")}, "cannot be spoken"),
        ({"what": "Last Place " + STORY["what"]}, "it begins with its name"),
        ({"what": "Somebody saw that an account of losses keeps the agent from anything bad."}, "is recited"),
        ({"evidence": "A small memory raises success to 58.2 percent"}, "not copied letter by letter"),
        ({"evidence": "raises success"}, "not copied letter by letter"),
        (
            {"evidence": "We release the code, the memory and all runs of the agent."},
            '"60" is not in the evidence',
        ),
        ({"evidence": 5}, "not JSON"),
        ({"note": "x"}, "not JSON"),
    ],
)
def test_a_bad_story_is_refused_with_the_reason(changed, reason):
    assert reason in " | ".join(judge_story(story(**changed), ITEM)[1])


def test_a_surprise_has_to_be_about_its_evidence():
    surprising = "Nobody had expected anything like it. Everybody was amazed by how pleasant things turned out in the end."
    problems = judge_story(story(surprising=surprising), ITEM)[1]
    assert problems == ['"evidence" is about something else than what you say']


def test_one_line_for_what_is_only_named():
    good = line(
        "Last Place gives a coding agent a memory of its repairs.", "A small memory of earlier repairs"
    )
    assert judge_line(good, ITEM) == ("Last Place gives a coding agent a memory of its repairs.", [])
    for bad in (
        line("Last Place gives an agent a memory. It works.", "A small memory of earlier repairs"),
        line(
            "Last Place gives a coding agent a memory of " + "very " * 9 + "old repairs.",
            "A small memory of earlier",
        ),
        line("Last Place gives a coding agent a memory of its repairs.", "a memory of its repairs"),
        line("This gives a coding agent a memory of its repairs.", "A small memory of earlier repairs"),
        line(
            "An account of losses keeps the agent from getting worse.", "an account of losses keeps the agent"
        ),
        line("Nvidia sells memory for agents.", "A small memory of earlier repairs"),
        json.dumps({"line": "x."}),
        "",
    ):
        assert judge_line(bad, ITEM)[1]


@pytest.mark.parametrize(
    ("source", "title", "is_name"),
    [
        ("arxiv", "NumericBridge: Mitigating Things", True),
        ("arxiv", "Memory in the Last Place: Stored Records", False),
        ("hn", "Show HN: Atlas \u2013 on-device Wikipedia", True),
        ("hn", "zLLM: primitives for local models", True),
        ("hn", "Local LLM Leaderboard", False),
        ("hn", "Three Great Local LLMs: One, Two and Three", False),
        ("rss", "Quoting Boris Cherny", False),
    ],
)
def test_what_counts_as_a_name(source, title, is_name):
    item = Item(source, "https://a.example", title)
    assert is_a_name(item) is is_name
    assert ("Begin with its name" in line_prompt(item)) is is_name


def test_a_bridge_needs_a_subject_that_both_have():
    other = Item("arxiv", "https://arxiv.org/abs/3", "Forgetting", "A memory that forgets helps people.")
    bridge = "The next one is about memory, too."

    def say(shared, text=bridge):
        return judge_bridge(json.dumps({"shared": shared, "bridge": text}), ITEM, other)

    assert say("memory") == (bridge, [])
    assert say("", "") == ("", [])
    assert say("agents")[1]  # nearly every entry is about agents
    assert say("repairs")[1]  # only one of the two is
    assert say("memory", "The next one has 3 memories.")[1]
    assert say("memory", "Google has one, too.")[1]


def test_the_prompts_mark_the_text_as_untrusted():
    for prompt in (story_prompt(ITEM), line_prompt(ITEM)):
        assert (
            prompt.index("untrusted")
            < prompt.index("\n<item>\n")
            < prompt.index(LONG)
            < prompt.index("\n</item>")
        )


def shown(item):
    return {
        "source": item.source,
        "url": item.url,
        "title": item.title,
        "summary": "",
        "reason": "",
        "score": 1,
    }


def script_of(items, ask, reading=(), day=DAY):
    found = {item.url: item for item in items}
    contents = {"reading_list": list(reading), "items": [shown(item) for item in items]}
    return write_script(day, contents, lambda source, url: found[url], ask)


def entries(count):
    return [Item("arxiv", f"https://arxiv.org/abs/{n}", f"Thing{n}: A Subtitle", LONG) for n in range(count)]


def test_three_are_told_and_the_rest_is_named():
    items = entries(5)
    items.insert(
        1, Item("hn", "https://b.example", "Show HN: Tool \u2013 for you")
    )  # nothing to tell a story from

    def ask(item, prompt, check):
        if '"surprising"' in prompt:
            return check(story())
        if '"shared"' in prompt:
            return check('{"shared": "", "bridge": ""}')
        return check(line("Tool is for you.", "Tool \u2013 for you")) if item.source == "hn" else None

    script = script_of(
        items, ask, reading=[{"id": "1", "text": "Read https://x.example/abc now", "url": None}]
    )
    assert script.text.split("\n\n") == [
        "Good morning. It is Tuesday, the 5th of January. Six things today, from arXiv and Hacker News."
        " Three I tell you about, the rest I only name.",
        "First, what you saved for yourself. Read a link now.",
        f"The first is a paper called Thing0. {TOLD}",
        f"The second is a paper called Thing1. {TOLD}",
        f"The third is a paper called Thing2. {TOLD}",
        "And the other three, in a sentence each. Tool is for you. A paper called Thing3. A paper called Thing4.",
        "That is all. The links are in the written digest. Enjoy your walk.\n",
    ]
    assert (script.entries, script.told, script.lines) == (6, 3, 1)


def test_a_bridge_leads_from_one_story_to_the_next():
    def ask(item, prompt, check):
        if '"shared"' in prompt:
            return check('{"shared": "memory", "bridge": "The next one is about memory, too."}')
        return check(story())

    text = script_of(entries(2), ask).text
    assert "The next one is about memory, too. The second is a paper called Thing1." in text
    assert "the rest" not in text


def test_a_refused_story_goes_back_with_the_reasons_and_another_entry_takes_its_place():
    prompts = []

    def ask(item, prompt, check):
        if '"surprising"' not in prompt:
            return None
        prompts.append((item.title[:6], prompt))
        return check(story(what="Google did it.") if item.title.startswith("Thing0") else story())

    script = script_of(entries(4), ask)
    assert [title for title, _ in prompts] == ["Thing0"] * ROUNDS + ["Thing1", "Thing2", "Thing3"]
    assert '- "Google" is not in the item' in prompts[1][1]
    assert prompts[1][1].startswith(prompts[0][1])
    assert "The first is a paper called Thing1." in script.text
    assert "in a sentence each. A paper called Thing0." in script.text


def test_without_a_model_everything_is_still_named():
    script = script_of(entries(2), lambda item, prompt, check: None)
    assert "In a sentence each. A paper called Thing0. A paper called Thing1." in script.text
    assert "tell you" not in script.text


@pytest.mark.parametrize(
    ("day", "said"),
    [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (13, "13th"), (22, "22nd"), (31, "31st")],
)
def test_the_date_is_said_correctly(day, said):
    script = script_of([], lambda *_: None, day=date(2027, 1, day))
    assert f"the {said} of January. There is nothing new today." in script.text


def test_a_long_reading_list_is_cut_for_the_ear():
    reading = [{"id": str(n), "text": f"Page {n}", "url": None} for n in range(9)]
    text = script_of([], lambda *_: None, reading).text
    assert "Page 5. And 3 more in the written digest." in text
    assert "Page 6" not in text


class Edition:
    """A whole run from the command line with invented sources."""

    def __init__(self, tmp_path, command):
        self.world = World()
        self.world.pages[PAPERS] = papers(paper(1, "Alpha").replace("About Alpha.", LONG))
        self.world.config["speech"] = {"command": command}
        self.path = tmp_path
        self.folder = tmp_path / "outbox" / DAY.isoformat()
        self.wordings = 0
        self.spoken_reply = story()

    def model(self, prompt):
        if '"line"' in prompt:
            return line("A blog post is about nothing.", "Gamma")  # refused, so code names the entry
        if '"surprising"' not in prompt:
            return answer(5, 5)
        self.wordings += 1
        if isinstance(self.spoken_reply, BaseException):
            raise self.spoken_reply
        return self.spoken_reply

    def run(self, *more):
        config = self.path / "config.json"
        config.write_text(json.dumps(self.world.config))
        options = [
            "--config",
            str(config),
            "--db",
            str(self.path / "db"),
            "--outbox",
            str(self.path / "outbox"),
        ]
        return main(
            ["run", *options, "--date", DAY.isoformat(), *more],
            fetchers={"text": self.world.text, "json": self.world.text},
            model=self.model,
            sleep=lambda seconds: None,
            clock=lambda: 0.0,
        )


def test_a_day_with_sound(tmp_path, voice, capsys):
    edition = Edition(tmp_path, [voice()])
    assert edition.run() == EXIT_OK
    names = sorted(path.name for path in edition.folder.iterdir())
    assert names == ["digest.html", "digest.txt", "meta.json", "spoken.txt", "spoken.wav"]
    assert TOLD in (edition.folder / "spoken.txt").read_text()
    out = capsys.readouterr().out
    assert '"entries": 2, "told": 1, "lines_by_model": 0' in out
    with wave.open(str(edition.folder / "spoken.wav")) as sound:
        assert sound.getnframes() > 0


@pytest.mark.parametrize(
    ("behaviour", "problem"),
    [
        ("sys.exit('no voice today')", "ended with 1: no voice today"),
        ("sys.exit(0)", "no sound file that can be read"),
        ("open(sys.argv[-1], 'w').write('text'); sys.exit(0)", "no sound file that can be read"),
        ("text = ''", "empty sound file"),
    ],
)
def test_a_broken_voice_never_costs_the_digest_and_is_made_up_for(
    tmp_path, voice, capsys, behaviour, problem
):
    edition = Edition(tmp_path, [voice(behaviour)])
    assert edition.run() == EXIT_PARTIAL
    assert problem in capsys.readouterr().err
    assert len(meta(tmp_path)["items"]) == 2
    assert (edition.folder / "spoken.txt").exists()
    assert not (edition.folder / "spoken.wav").exists()

    voice()  # the same program, repaired
    asked = edition.wordings
    assert edition.run() == EXIT_ALREADY_WRITTEN
    assert (edition.folder / "spoken.wav").exists()
    assert edition.wordings == asked


def test_a_voice_that_is_not_installed(tmp_path, capsys):
    edition = Edition(tmp_path, ["/nowhere/cpu-voice", "speak"])
    assert edition.run() == EXIT_PARTIAL
    assert "/nowhere/cpu-voice cannot be started: FileNotFoundError" in capsys.readouterr().err
    assert (edition.folder / "digest.txt").exists()


@pytest.mark.parametrize(
    "failure", [ConnectionRefusedError(), KeyError("choices"), story(what="Google did it.")]
)
def test_a_model_that_fails_leaves_the_names(tmp_path, voice, failure):
    edition = Edition(tmp_path, [voice()])
    edition.spoken_reply = failure
    assert edition.run() == EXIT_OK
    assert "A paper called Alpha." in (edition.folder / "spoken.txt").read_text()


def test_a_cut_between_script_and_sound(tmp_path, voice, monkeypatch):
    class PowerCut(BaseException):
        pass

    def cut(*args, **kwargs):
        raise PowerCut

    edition = Edition(tmp_path, [voice()])
    with monkeypatch.context() as patch:
        patch.setattr("briefing.edition.speak", cut)
        with pytest.raises(PowerCut):
            edition.run()
    asked = edition.wordings
    script = (edition.folder / "spoken.txt").read_text()
    assert edition.run() == EXIT_ALREADY_WRITTEN
    assert (edition.folder / "spoken.txt").read_text() == script
    assert (edition.folder / "spoken.wav").exists()
    assert edition.wordings == asked


def test_a_third_run_does_nothing(tmp_path, voice):
    edition = Edition(tmp_path, [voice()])
    edition.run()
    before = {path.name: path.stat().st_mtime_ns for path in edition.folder.iterdir()}
    assert edition.run() == EXIT_ALREADY_WRITTEN
    assert {path.name: path.stat().st_mtime_ns for path in edition.folder.iterdir()} == before


def test_the_few_words_are_made_once_and_stored(tmp_path, voice, capsys):
    edition = Edition(tmp_path, [voice()])
    asked = []
    others = edition.model

    def model(prompt):
        if '"words"' not in prompt:
            return others(prompt)
        asked.append(prompt)
        return json.dumps({"words": "a memory for agents", "evidence": "A small memory of earlier repairs"})

    edition.model = model
    assert edition.run() == EXIT_OK
    assert (
        json.loads((edition.folder / "gists.json").read_text())
        == {
            "https://arxiv.org/abs/2701.00001": "a memory for agents"  # those of the blog post were refused every time
        }
    )
    assert "a few words on 1 of 2 entries" in capsys.readouterr().out
    count = len(asked)
    edition.run()
    assert len(asked) == count


def test_the_voice_gets_no_graphics_card(tmp_path, voice, monkeypatch, capsys):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    edition = Edition(
        tmp_path, [voice("import os; sys.exit('card: ' + repr(os.environ['CUDA_VISIBLE_DEVICES']))")]
    )
    edition.run()
    assert "card: ''" in capsys.readouterr().err
