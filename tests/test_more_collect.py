import pytest

from briefing.collect import collect_arxiv, collect_feeds, collect_hn
from briefing.store import Store

FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2701.00001v1</id><title>P1</title><summary>s</summary></entry>
<entry><id>http://arxiv.org/abs/2701.00002v1</id><title>P2</title><summary>s</summary></entry></feed>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>E</title><link href="e1"/></entry></feed>"""


class Limiter:
    def __init__(self):
        self.waits = 0

    def wait(self):
        self.waits += 1


def test_arxiv_default_size_and_partial_overlap():
    store, limiter, urls = Store(), Limiter(), []
    store_before = store.count()

    def fetch_text(url):
        urls.append(url)
        return FEED

    assert collect_arxiv(["stat.ML"], fetch_text, limiter, store) == 2
    assert urls[0].endswith(
        "search_query=cat:stat.ML&sortBy=submittedDate&sortOrder=descending&max_results=50"
    )
    more = FEED.replace(
        "</feed>",
        "<entry><id>http://arxiv.org/abs/2701.00003v2</id><title>P3</title><summary>s</summary></entry></feed>",
    )
    assert collect_arxiv(["stat.ML"], lambda u: more, limiter, store) == 1
    assert store.count() == store_before + 3 and limiter.waits == 2


def test_hn_query_is_url_encoded_and_errors_surface():
    store, urls = Store(), []

    def fetch_json(url):
        urls.append(url)
        return {"hits": [{"objectID": "7", "title": "T"}]}

    assert collect_hn("rust & c++ tutor", fetch_json, store) == 1
    assert urls == ["https://hn.algolia.com/api/v1/search_by_date?tags=story&query=rust+%26+c%2B%2B+tutor"]
    assert collect_hn("rust & c++ tutor", fetch_json, store) == 0

    def always_down(url):
        raise OSError("down")

    slept = []
    with pytest.raises(OSError):
        collect_hn("x", always_down, store, attempts=2, delay=3.0, sleep=slept.append)
    assert slept == [3.0]


def test_feeds_relative_links_and_error_names():
    store = Store()

    def fetch_text(url):
        if "timeout" in url:
            raise TimeoutError("slow")
        if "weird" in url:
            raise KeyError("boom")
        return ATOM

    result = collect_feeds(
        [
            "https://a.example/blog/atom.xml",
            "https://timeout.example/f",
            "https://weird.example/f",
            "https://a.example/blog/atom.xml",
        ],
        fetch_text,
        store,
    )
    assert result == {
        "https://a.example/blog/atom.xml": 0,
        "https://timeout.example/f": "error: TimeoutError",
        "https://weird.example/f": "error: KeyError",
    } or result == {
        "https://a.example/blog/atom.xml": 1,
        "https://timeout.example/f": "error: TimeoutError",
        "https://weird.example/f": "error: KeyError",
    }
    assert [i.url for i in store.all()] == ["https://a.example/blog/e1"]
    assert collect_feeds([], fetch_text, store) == {}
