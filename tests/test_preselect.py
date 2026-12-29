"""A limit on the questions keeps the promising entries and says what it left out."""

import json
from datetime import timedelta

import pytest
from world import DAY, PAPERS, World, answer, meta, paper, papers

from briefing.config import ConfigError, load_config, validate_config
from briefing.interests import parse_interests
from briefing.models import Item
from briefing.preselect import worth_asking


def test_answered_items_are_free_and_keywords_go_first():
    items = [
        Item("s", str(number), title) for number, title in enumerate(["x", "robot", "y", "robot arm", "z"])
    ]
    items[2].points = 50
    profile = parse_interests("# Machines\n- robot\n- arm")
    chosen = lambda count: [item.url for item in worth_asking(items, count, lambda i: i.url == "0", profile)]  # noqa: E731
    assert chosen(1) == ["0", "3"]
    assert chosen(2) == ["0", "1", "3"]
    assert chosen(3) == ["0", "1", "2", "3"]
    assert chosen(9) == ["0", "1", "2", "3", "4"]


@pytest.fixture
def world(tmp_path):
    invented = World()
    invented.pages[PAPERS] = papers(
        *(paper(number, f"Paper {number}") for number in range(1, 5)), paper(5, "Tutor")
    )
    (tmp_path / "interests.md").write_text("# Teaching\n- tutor")
    invented.config["scoring"] = {"questions": 2, "interests": str(tmp_path / "interests.md")}
    return invented


def test_a_run_with_a_limit(world, tmp_path):
    world.run(tmp_path)
    assert len(world.asked) == 2
    assert "Tutor" in world.asked
    text = (tmp_path / "outbox" / DAY.isoformat() / "digest.txt").read_text()
    assert "- 4 entries with the fewest of your keywords were not judged." in text
    assert (meta(tmp_path)["scored"], meta(tmp_path)["unscored"]) == (2, 0)

    # the next day has its own questions, for what was left out
    world.run(tmp_path, DAY + timedelta(days=1))
    assert len(world.asked) == 4
    assert len(set(world.asked)) == 4


def test_the_order_can_favour_the_best_topic(tmp_path):
    world = World()
    world.replies = {"Alpha": answer(0, 10), "Beta": answer(4, 3), "Gamma": answer(0, 0)}  # weights 2 and 1
    world.run(tmp_path)
    assert [item["title"] for item in meta(tmp_path)["items"]][:2] == ["Beta", "Alpha"]
    world.config["scoring"] = {"questions": 5, "order": "best topic"}
    world.run(tmp_path, force=True)
    assert [(item["title"], item["score"]) for item in meta(tmp_path)["items"]][:2] == [
        ("Alpha", 5.0),
        ("Beta", 4.0),
    ]


def test_a_broken_keyword_file_is_named_before_anything_starts(world, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(world.config))
    assert load_config(tmp_path / "config.json")["scoring"]["questions"] == 2
    (tmp_path / "interests.md").write_text("- no heading")
    with pytest.raises(ConfigError, match="scoring.interests: line 1"):
        load_config(tmp_path / "config.json")
    (tmp_path / "interests.md").unlink()
    with pytest.raises(ConfigError, match="scoring.interests: cannot be read: FileNotFoundError"):
        load_config(tmp_path / "config.json")


@pytest.mark.parametrize(
    ("scoring", "problem"),
    [
        (5, "scoring: must be an object"),
        ({}, "scoring.questions: must be an integer from 1 to 5000"),
        ({"questions": 0}, "scoring.questions: must be an integer from 1 to 5000"),
        (
            {"questions": 5, "interests": "x.md"},
            'scoring.interests: must be a path that starts with "/" or "~/"',
        ),
        ({"questions": 5, "order": "x"}, "scoring.order: must be one of mean, best topic"),
        ({"questions": 5, "more": 1}, "scoring.more: unknown key"),
    ],
)
def test_the_setting_is_checked(scoring, problem):
    assert validate_config(World().config | {"scoring": scoring}) == [problem]
    assert validate_config(World().config | {"scoring": {"questions": 5, "interests": "~/i.md"}}) == []
