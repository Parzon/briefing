from datetime import UTC, datetime

import pytest

from briefing.arxiv import parse_feed, query_url

FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2501.00001v10</id><published>2025-01-01T00:00:01Z</published><title>\tA\n\n  B   C </title><summary>one\ttwo\n\nthree</summary></entry>
<entry><id>http://arxiv.org/abs/math/0309136v2</id><title>T</title><summary></summary></entry>
</feed>"""


def test_versions_whitespace_and_old_ids():
    a, b = parse_feed(FEED)
    assert (a.external_id, a.url, a.title, a.summary) == (
        "2501.00001",
        "https://arxiv.org/abs/2501.00001",
        "A B C",
        "one two three",
    )
    assert a.published == datetime(2025, 1, 1, 0, 0, 1, tzinfo=UTC)
    assert (b.external_id, b.url, b.summary, b.published) == (
        "math/0309136",
        "https://arxiv.org/abs/math/0309136",
        "",
        None,
    )
    assert a.source == b.source == "arxiv"


def test_query_url_single_category_and_default_size():
    assert query_url(["stat.ML"]) == (
        "http://export.arxiv.org/api/query?search_query=cat:stat.ML&sortBy=submittedDate&sortOrder=descending&max_results=50"
    )


def test_garbage_raises_value_error():
    with pytest.raises(ValueError):
        parse_feed("this is not xml at all")
