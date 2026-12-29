"""The owner's list: read whatever is in the file, show each entry in one digest and never again."""

import json
import re
from datetime import timedelta

import pytest
from world import DAY, World, meta

from briefing.reading_list import MAX_TEXT, ReadingEntry, ReadingList, parse, read
from briefing.runner import EXIT_OK, EXIT_PARTIAL, run, validate_config


def line(number, text="A page", url="https://a.example/x"):
    return json.dumps({"id": f"id-{number}", "added": "2027-01-04T00:30:00Z", "url": url, "text": text})


@pytest.fixture
def world(tmp_path):
    invented = World()
    invented.config["reading_list"] = str(tmp_path / "reading.jsonl")
    return invented


def write(tmp_path, *lines):
    (tmp_path / "reading.jsonl").write_text("".join(f"{text}\n" for text in lines), encoding="utf-8")


def shown(tmp_path, day=DAY):
    return [entry["id"] for entry in meta(tmp_path, day)["reading_list"]]


def digest(tmp_path, ending="txt", day=DAY):
    return (tmp_path / "outbox" / day.isoformat() / f"digest.{ending}").read_text(encoding="utf-8")


def test_an_absent_file_is_normal(world, tmp_path):
    assert read(tmp_path / "nope.jsonl") == ReadingList()
    result = world.run(tmp_path)
    assert result["exit_code"] == EXIT_OK
    assert shown(tmp_path) == []
    assert "reading list" not in digest(tmp_path)


def test_entries_come_first_in_a_section_of_their_own(world, tmp_path):
    write(tmp_path, line(1), line(2, "Buy a lamp", None), line(3, "", "https://b.example/y"))
    world.run(tmp_path)
    assert digest(tmp_path).startswith(
        "Briefing 2027-01-05\n\n"
        "From your reading list\n"
        "- A page\n  https://a.example/x\n"
        "- Buy a lamp\n"
        "- https://b.example/y\n\n"
        "Found for you\n\n"
        "1. "
    )
    page = digest(tmp_path, "html")
    assert page.index("From your reading list") < page.index("<ol>")
    assert '<li><a href="https://a.example/x">A page</a></li>' in page
    assert "<li>Buy a lamp</li>" in page
    assert meta(tmp_path)["subject"] == "Briefing 2027-01-05: 3 items, 3 from your reading list"


def test_each_entry_is_shown_once_even_after_a_year(world, tmp_path):
    write(tmp_path, line(1))
    world.run(tmp_path)
    write(tmp_path, line(1), line(2, "Later"))
    world.run(tmp_path, DAY + timedelta(days=1))
    world.run(tmp_path, DAY + timedelta(days=400))
    assert shown(tmp_path) == ["id-1"]
    assert shown(tmp_path, DAY + timedelta(days=1)) == ["id-2"]
    assert shown(tmp_path, DAY + timedelta(days=400)) == []


def test_writing_a_day_again_keeps_its_entries_and_takes_none_from_other_days(world, tmp_path):
    write(tmp_path, line(1))
    world.run(tmp_path)
    write(tmp_path, line(1), line(2))
    world.run(tmp_path, DAY + timedelta(days=1))
    world.run(tmp_path, force=True)
    assert shown(tmp_path) == ["id-1"]


def test_a_day_that_was_cut_off_shows_them_the_next_time(world, tmp_path):
    class PowerCut(BaseException):
        pass

    write(tmp_path, line(1))
    world.replies = {"Beta": PowerCut()}
    with pytest.raises(PowerCut):
        world.run(tmp_path)
    world.replies = {}
    world.run(tmp_path, DAY + timedelta(days=1))
    assert shown(tmp_path, DAY + timedelta(days=1)) == ["id-1"]


def test_damaged_lines_cost_only_themselves_and_are_reported(world, tmp_path):
    (tmp_path / "reading.jsonl").write_bytes(
        b'{"id": "a", "url": null, "text": "\xe0\xa4\xa8\xe0\xa5\x8b\xe0\xa4\x9f"}\n'
        b"\n"
        b"not json\n"
        b'{"id": "b", "text": "\xff"}\n'
        b'{"id": 5, "text": "x"}\n'
        b'{"id": "c", "text": "", "url": null}\n'
        b'{"id": "d", "text": "x", "url": ["https://a.example"]}\n'
        b"[]\n"
        b'{"id": "a", "text": "again"}\n'
        b'{"id": "e", "text": "no newline at the end"}'
    )
    result = world.run(tmp_path)
    assert result["exit_code"] == EXIT_PARTIAL
    assert result["problems"] == ["reading list: 6 lines cannot be read"] == meta(tmp_path)["problems"]
    assert [entry["text"] for entry in meta(tmp_path)["reading_list"]] == ["नोट", "no newline at the end"]


def test_a_file_that_cannot_be_read_does_not_stop_the_digest(world, tmp_path):
    (tmp_path / "reading.jsonl").mkdir()
    result = world.run(tmp_path)
    assert result["problems"] == ["reading list: error: IsADirectoryError"]
    assert len(meta(tmp_path)["items"]) == 3


def test_text_from_the_phone_cannot_break_the_digest(world, tmp_path):
    write(
        tmp_path,
        line(1, "<script>alert(1)</script>\n1. Fake entry", "javascript:alert(1)"),
        line(2, "x" * 5000, 'https://a.example/"><img src=x>'),
    )
    world.run(tmp_path)
    page = digest(tmp_path, "html")
    assert "<script" not in page
    assert "<img" not in page
    assert "javascript:" not in page
    assert not re.search(r"^1\. Fake", digest(tmp_path), re.M)
    assert max(map(len, digest(tmp_path).splitlines())) <= MAX_TEXT + 2


def test_an_address_that_must_not_be_followed_is_shown_as_text():
    assert parse(line(1, "", "ftp://old.example/file").encode()).entries == (
        ReadingEntry("id-1", "ftp://old.example/file", None),
    )


def test_an_entry_from_the_list_is_not_offered_again_as_a_find(world, tmp_path):
    write(tmp_path, line(1, "Seen", "https://lab.example/gamma?utm_source=x"))
    world.run(tmp_path)
    world.run(tmp_path, DAY + timedelta(days=1))
    assert "Gamma" not in digest(tmp_path)
    assert "Gamma" not in digest(tmp_path, day=DAY + timedelta(days=1))
    assert "Gamma" not in world.asked


def test_without_the_setting_nothing_changes(tmp_path):
    world = World()
    write(tmp_path, line(1))
    world.run(tmp_path)
    assert "reading_list" not in meta(tmp_path)


def test_a_home_folder_in_the_path(world, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    world.config["reading_list"] = "~/reading.jsonl"
    write(tmp_path, line(1))
    world.run(tmp_path)
    assert shown(tmp_path) == ["id-1"]


def test_a_model_that_is_down_is_named_in_the_digest(tmp_path):
    def down(prompt):
        raise ConnectionRefusedError

    world = World()
    run(
        world.config,
        DAY,
        db_path=tmp_path / "db.sqlite",
        outbox=tmp_path / "outbox",
        fetchers={"text": world.text, "json": world.text},
        model=down,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
    )
    assert digest(tmp_path).endswith(
        "No items today.\n\nNotes\n- The model did not answer about 3 of 3 entries. The next run asks again.\n"
    )
    assert "Notes" in digest(tmp_path, "html")


@pytest.mark.parametrize(
    ("more", "problem"),
    [
        ({"reading_list": 5}, 'reading_list: must be a path that starts with "/" or "~/"'),
        ({"reading_list": "list.jsonl"}, 'reading_list: must be a path that starts with "/" or "~/"'),
        ({"speech": []}, "speech: must be an object"),
        ({"speech": {}}, "speech.command: must be a non-empty list of strings"),
        ({"speech": {"command": "cpu-voice speak"}}, "speech.command: must be a non-empty list of strings"),
        ({"speech": {"command": ["x"], "voice": "a"}}, "speech.voice: unknown key"),
    ],
)
def test_the_new_settings_are_checked(more, problem):
    assert validate_config(World().config | more) == [problem]
    assert validate_config(World().config | {"reading_list": "~/x", "speech": {"command": ["x"]}}) == []
