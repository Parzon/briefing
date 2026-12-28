from datetime import datetime, timezone
from pathlib import Path

import pytest

from briefing.arxiv import parse_feed, query_url

SAMPLE = (Path(__file__).parent / "fixtures" / "arxiv_sample.xml").read_text()


def test_query_url():
    assert query_url(["cs.CL", "cs.LG"], 25) == (
        "http://export.arxiv.org/api/query?search_query=cat:cs.CL+OR+cat:cs.LG"
        "&sortBy=submittedDate&sortOrder=descending&max_results=25")


def test_query_url_needs_a_category():
    with pytest.raises(ValueError):
        query_url([])


def test_parse_skips_entries_without_id():
    items = parse_feed(SAMPLE)
    assert [i.external_id for i in items] == ["2612.01234", "hep-th/9901001", "2612.09999"]


def test_parse_first_entry_fields():
    it = parse_feed(SAMPLE)[0]
    assert it.source == "arxiv"
    assert it.url == "https://arxiv.org/abs/2612.01234"
    assert it.title == "Small Models, Strict Rules: Tool Calling Without a Net"
    assert it.summary == "We study tool calling in small models. Results are mixed."
    assert it.published == datetime(2026, 12, 18, 17, 59, 59, tzinfo=timezone.utc)


def test_old_style_id_and_missing_date():
    items = parse_feed(SAMPLE)
    assert items[1].url == "https://arxiv.org/abs/hep-th/9901001"
    assert items[2].published is None


def test_empty_feed():
    assert parse_feed('<feed xmlns="http://www.w3.org/2005/Atom"></feed>') == []


def test_bad_xml_raises_value_error():
    with pytest.raises(ValueError):
        parse_feed("<feed><entry></feed>")
