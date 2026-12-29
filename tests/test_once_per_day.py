"""A day that is run twice, cut in the middle, or run by two processes at once."""

from datetime import timedelta

import pytest
from world import DAY, FEED, PAPERS, World, answer, meta

from briefing.__main__ import main
from briefing.lock import BusyError, only_one
from briefing.runner import EXIT_BUSY, EXIT_OK, EXIT_PARTIAL
from briefing.store import Store


class PowerCut(BaseException):
    """Not an Exception, so nothing in the program may catch it: like a kill at that line."""


def test_second_run_of_the_day_asks_the_model_nothing(tmp_path):
    world = World()
    world.run(tmp_path)
    first = meta(tmp_path)
    assert sorted(world.asked) == ["Alpha", "Beta", "Gamma"]

    world.asked.clear()
    result = world.run(tmp_path, force=True)

    assert result["exit_code"] == EXIT_OK
    assert world.asked == []
    assert meta(tmp_path)["items"] == first["items"]
    assert meta(tmp_path)["scored"] == 3


def test_the_next_day_asks_only_about_what_is_new_or_was_not_shown(tmp_path):
    world = World()
    world.config["limits"]["items"] = 1
    world.run(tmp_path)
    world.asked.clear()

    world.run(tmp_path, DAY + timedelta(days=1))

    assert world.asked == []
    assert len(meta(tmp_path, DAY + timedelta(days=1))["items"]) == 1


def test_changed_topics_or_text_ask_again(tmp_path):
    world = World()
    world.run(tmp_path)
    world.asked.clear()

    world.config["topics"] = ["small models", "gardening"]
    world.config["weights"] = {"small models": 2, "gardening": 1}
    result = world.run(tmp_path, force=True)

    assert sorted(world.asked) == ["Alpha", "Beta", "Gamma"]
    assert result["exit_code"] == EXIT_OK
    assert (
        meta(tmp_path)["unscored"] == 3
    )  # the answers of this model name the old topics, so all are refused


def test_changed_weights_do_not_ask_again(tmp_path):
    world = World()
    world.run(tmp_path)
    world.asked.clear()
    world.config["weights"] = {"small models": 1, "tutoring": 9}
    world.run(tmp_path, force=True)
    assert world.asked == []


def test_another_model_is_asked_for_itself_and_each_keeps_its_answers(tmp_path):
    world = World()
    world.run(tmp_path)
    assert meta(tmp_path)["model"] == "first model"
    world.asked.clear()

    world.model_name = "second model"
    world.run(tmp_path, force=True)
    assert sorted(world.asked) == ["Alpha", "Beta", "Gamma"]
    assert meta(tmp_path)["model"] == "second model"
    world.asked.clear()

    world.model_name = "first model"
    world.run(tmp_path, force=True)
    assert world.asked == []


def test_a_model_that_is_away_does_not_cost_the_kept_scores(tmp_path):
    world = World()
    world.run(tmp_path)
    world.asked.clear()
    world.model_name = ConnectionRefusedError()
    world.run(tmp_path, force=True)
    assert world.asked == []
    assert meta(tmp_path)["scored"] == 3
    assert meta(tmp_path)["model"] is None


def test_refused_answers_and_model_errors_are_asked_again(tmp_path):
    world = World()
    world.replies = {"Alpha": "no json", "Beta": TimeoutError("busy")}
    world.run(tmp_path)
    world.asked.clear()

    world.replies = {}
    world.run(tmp_path, force=True)

    assert sorted(world.asked) == ["Alpha", "Beta"]
    assert meta(tmp_path)["scored"] == 3


def test_a_damaged_kept_reply_is_asked_again(tmp_path):
    world = World()
    world.run(tmp_path)
    store = Store(str(tmp_path / "db.sqlite"))
    store._conn.execute("UPDATE replies SET reply = 'x' WHERE item_id = 1")
    store._conn.commit()
    store.close()
    world.asked.clear()
    world.run(tmp_path, force=True)
    assert len(world.asked) == 1
    assert meta(tmp_path)["scored"] == 3


def test_power_cut_while_scoring_keeps_what_was_paid_for(tmp_path):
    world = World()
    world.replies = {"Beta": PowerCut()}
    with pytest.raises(PowerCut):
        world.run(tmp_path)
    assert not (tmp_path / "outbox" / DAY.isoformat()).exists()
    assert world.fetched == [PAPERS, FEED]
    scored_before = [title for title in world.asked if title != "Beta"]
    world.fetched.clear()
    world.asked.clear()

    world.replies = {}
    result = world.run(tmp_path)

    assert result["exit_code"] == EXIT_OK
    assert world.fetched == []  # both sources had answered in full
    assert not set(world.asked) & set(scored_before)
    assert meta(tmp_path)["sources"] == {"papers": 2, "blogs": {FEED: 1}}
    assert len(meta(tmp_path)["items"]) == 3


def test_power_cut_between_two_sources_asks_only_the_second(tmp_path):
    world = World()
    page = world.pages[FEED]
    world.pages[FEED] = PowerCut()
    with pytest.raises(PowerCut):
        world.run(tmp_path)
    world.fetched.clear()
    world.pages[FEED] = page
    world.run(tmp_path)
    assert world.fetched == [FEED]


def test_a_failed_source_is_asked_again_on_the_same_day(tmp_path):
    world = World()
    page = world.pages[FEED]
    world.pages[FEED] = OSError("down")
    assert world.run(tmp_path)["exit_code"] == EXIT_PARTIAL
    world.fetched.clear()
    world.pages[FEED] = page

    (tmp_path / "outbox" / DAY.isoformat() / "meta.json").unlink()
    assert world.run(tmp_path)["exit_code"] == EXIT_OK

    assert world.fetched == [FEED]


def test_two_runs_at_once(tmp_path, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        '{"sources": [{"name": "p", "type": "arxiv", "categories": ["cs.CL"]}], "topics": ["a"], "weights": {"a": 1}}'
    )
    options = [
        "run",
        "--config",
        str(config),
        "--db",
        str(tmp_path / "db"),
        "--outbox",
        str(tmp_path / "out"),
    ]

    def nobody(_: str) -> str:
        raise AssertionError("must not be called")

    with only_one(tmp_path / "db.lock"):
        code = main(
            [*options, "--date", "2027-01-05"], fetchers={"text": nobody, "json": nobody}, model=nobody
        )

    assert code == EXIT_BUSY
    assert capsys.readouterr().err == "busy: another run is going\n"
    assert not (tmp_path / "out").exists()


def test_the_lock_is_free_again_after_the_block_and_after_an_error(tmp_path):
    lock = tmp_path / "x.lock"
    with pytest.raises(RuntimeError, match="boom"), only_one(lock):
        with pytest.raises(BusyError), only_one(lock):
            pass
        raise RuntimeError("boom")
    with only_one(lock):
        pass


def test_a_scored_entry_with_the_same_url_from_two_sources_is_asked_once(tmp_path):
    world = World()
    world.config["sources"].append({"name": "more", "type": "rss", "feeds": ["https://b.example/f"]})
    world.pages["https://b.example/f"] = world.pages[FEED]
    world.replies = {"Gamma": answer(9, 9)}
    world.run(tmp_path)
    assert world.asked.count("Gamma") == 1
