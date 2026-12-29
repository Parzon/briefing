"""The spoken edition: code decides what is said, the model only words it, and the digest never waits for the voice."""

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
from briefing.spoken import build_prompt, check_wording, write_script

LONG = (
    "We test Qwen3.5-4B on 1,625 issues of three projects. A small memory of earlier repairs raises success from 24 to "
    "56 percent, and an account of losses keeps the agent from getting worse."
)
GOOD = (
    "A coding agent gets a small memory of earlier repairs. On more than a few projects it then solves 56 percent of "
    "the issues, and a simple account of losses keeps it from getting worse."
)
ITEM = Item("arxiv", "https://arxiv.org/abs/1", "Last Place", LONG)

VOICE = """#!{python}
import sys, wave
text = sys.stdin.read()
{behaviour}
with wave.open(sys.argv[sys.argv.index("--out") + 1], "wb") as sound:
    sound.setnchannels(1); sound.setsampwidth(2); sound.setframerate(100)
    sound.writeframes(b"\\0\\0" * 40 * len(text.split()))
"""


def reply(text):
    return json.dumps({"spoken": text})


@pytest.fixture
def voice(tmp_path):
    def make(behaviour=""):
        path = tmp_path / "voice"
        path.write_text(VOICE.format(python=sys.executable, behaviour=behaviour))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path)

    return make


def test_a_true_wording_is_accepted():
    assert check_wording(reply(f"  {GOOD} "), ITEM) == GOOD
    assert check_wording(f"```json\n{reply(GOOD)}\n```", ITEM) == GOOD


@pytest.mark.parametrize(
    "bad",
    [
        reply(GOOD.replace("56", "65")),
        reply(GOOD.replace("A coding agent", "Google's coding agent")),
        reply("Too short."),
        reply(GOOD + " " + GOOD + " " + GOOD),
        reply(GOOD.rstrip(".")),
        reply(GOOD.replace("small memory", "**small** memory")),
        reply(GOOD.replace("small memory", "memory from https://a.example")),
        reply(GOOD.replace(". On", ".\nOn")),
        reply(""),
        json.dumps({"spoken": 5}),
        json.dumps({"spoken": GOOD, "note": "x"}),
        json.dumps([GOOD]),
        GOOD,
        "",
    ],
)
def test_anything_else_is_refused(bad):
    assert check_wording(bad, ITEM) is None


def test_the_prompt_marks_the_text_as_untrusted():
    prompt = build_prompt(ITEM)
    assert (
        prompt.index("untrusted")
        < prompt.index("\n<item>\n")
        < prompt.index(LONG)
        < prompt.index("\n</item>")
    )


def shown(item, summary="About it."):
    return {
        "source": item.source,
        "url": item.url,
        "title": item.title,
        "summary": summary,
        "reason": "",
        "score": 1,
    }


def test_order_and_facts_come_from_code():
    post = Item("hn", "https://b.example", "Show HN: A tool – for you (new) & me")
    blog = Item("rss", "https://c.example", "Why Tests Matter: A Long Story", "Short.")
    day = {
        "reading_list": [{"id": "1", "text": "Read https://x.example/abc now", "url": None}],
        "items": [shown(ITEM), shown(post, "A tool for 5 people."), shown(blog, "Tests, 100% of them.")],
    }
    script = write_script(
        date(2026, 12, 29),
        day,
        lambda source, url: {i.url: i for i in (ITEM, post, blog)}[url],
        lambda *_: GOOD,
    )
    assert (
        script.text.split("\n\n")
        == [
            "Good morning. It is Tuesday, the 29th of December."
            " I have 1 thing from your own reading list, and 3 things I found for you.",
            "You saved these for yourself. Read a link now.",
            "Now what I found.",
            f"Number 1, a paper: Last Place. {GOOD}",
            "Number 2, from Hacker News: A tool, for you, new, and me.",  # its summary has a 5 that is not in the title
            "Number 3, from the blogs: Why Tests Matter.",  # 100 percent is not in the entry either
            "That is all for today. The links are in the written digest. Enjoy your walk.\n",
        ]
    )
    assert (script.entries, script.worded) == (3, 1)


@pytest.mark.parametrize(
    ("day", "said"),
    [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (13, "13th"), (22, "22nd"), (31, "31st")],
)
def test_the_date_is_said_correctly(day, said):
    script = write_script(date(2027, 1, day), {"items": []}, lambda *_: None, lambda *_: None)
    assert f"the {said} of January. There is nothing new today." in script.text


def test_a_long_reading_list_is_cut_for_the_ear():
    day = {"reading_list": [{"id": str(n), "text": f"Page {n}", "url": None} for n in range(9)], "items": []}
    text = write_script(DAY, day, lambda *_: None, lambda *_: None).text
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
        self.spoken_reply = reply(GOOD)

    def model(self, prompt):
        if '"spoken"' not in prompt:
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
    assert GOOD in (edition.folder / "spoken.txt").read_text()
    out = capsys.readouterr().out
    assert '"entries": 2, "worded_by_model": 1' in out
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
    "failure", [ConnectionRefusedError(), KeyError("choices"), reply("Nonsense by Google.")]
)
def test_a_model_that_fails_leaves_a_plainer_script(tmp_path, voice, failure):
    edition = Edition(tmp_path, [voice()])
    edition.spoken_reply = failure
    assert edition.run() == EXIT_OK
    assert "a paper: Alpha." in (edition.folder / "spoken.txt").read_text()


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
    script = (edition.folder / "spoken.txt").read_text()
    assert edition.run() == EXIT_ALREADY_WRITTEN
    assert (edition.folder / "spoken.txt").read_text() == script
    assert (edition.folder / "spoken.wav").exists()
    assert edition.wordings == 1


def test_a_third_run_does_nothing(tmp_path, voice):
    edition = Edition(tmp_path, [voice()])
    edition.run()
    before = {path.name: path.stat().st_mtime_ns for path in edition.folder.iterdir()}
    assert edition.run() == EXIT_ALREADY_WRITTEN
    assert {path.name: path.stat().st_mtime_ns for path in edition.folder.iterdir()} == before


def test_the_voice_gets_no_graphics_card(tmp_path, voice, monkeypatch, capsys):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    edition = Edition(
        tmp_path, [voice("import os; sys.exit('card: ' + repr(os.environ['CUDA_VISIBLE_DEVICES']))")]
    )
    edition.run()
    assert "card: ''" in capsys.readouterr().err
