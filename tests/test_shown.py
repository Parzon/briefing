import json
from datetime import date

from briefing.shown import MEMORY_DAYS, shown_urls

DAY = date(2026, 12, 29)


def write(outbox, day, text):
    folder = outbox / day
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(text)


def test_both_forms_of_entries_are_remembered(tmp_path):
    write(
        tmp_path,
        "2026-12-28",
        json.dumps({"items": [{"url": "https://a.example/x"}, {"title": "no url"}, 7]}),
    )
    write(tmp_path, "2026-12-20", json.dumps({"items": ["https://b.example/y"]}))
    assert shown_urls(tmp_path, DAY) == {"https://a.example/x", "https://b.example/y"}


def test_today_the_future_and_the_distant_past_do_not_count(tmp_path):
    for day in ("2026-12-29", "2026-12-30", "2026-10-01"):
        write(tmp_path, day, json.dumps({"items": [f"https://{day}.example/"]}))
    assert MEMORY_DAYS == 60
    assert shown_urls(tmp_path, DAY) == set()


def test_unfinished_and_damaged_days_showed_nothing(tmp_path):
    (tmp_path / "2026-12-28").mkdir()
    write(tmp_path, "2026-12-27", "{half")
    write(tmp_path, "2026-12-26", "[]")
    write(tmp_path, "2026-12-25", '{"items": null}')
    assert shown_urls(tmp_path, DAY) == set()
    assert shown_urls(tmp_path / "absent", DAY) == set()


def test_the_same_page_with_a_tracking_address_is_the_same_page(tmp_path):
    write(tmp_path, "2026-12-28", json.dumps({"items": ["https://a.example/x?utm_source=feed"]}))
    write(tmp_path, "2026-12-27", json.dumps({"items": ["https://a.example/x"]}))
    assert len(shown_urls(tmp_path, DAY)) == 1
