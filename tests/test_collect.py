from pathlib import Path

from briefing.collect import collect_arxiv, collect_feeds, collect_hn
from briefing.store import Store

ARXIV_XML = (Path(__file__).parent / "fixtures" / "arxiv_sample.xml").read_text()
RSS = """<rss version="2.0"><channel>
<item><title>One</title><link>/1</link></item><item><title>Two</title><link>/2</link></item>
</channel></rss>"""


class Limiter:
    def __init__(self):
        self.waits = 0

    def wait(self):
        self.waits += 1
        return 0.0


def test_collect_arxiv_waits_fetches_and_counts_new_rows():
    store, limiter, seen = Store(), Limiter(), []

    def fetch_text(url):
        assert limiter.waits == len(seen) + 1, "limiter.wait() must be called before each fetch"
        seen.append(url)
        return ARXIV_XML

    assert collect_arxiv(["cs.CL", "cs.LG"], fetch_text, limiter, store, max_results=25) == 3
    assert seen == [
        "http://export.arxiv.org/api/query?search_query=cat:cs.CL+OR+cat:cs.LG"
        "&sortBy=submittedDate&sortOrder=descending&max_results=25"
    ]
    assert collect_arxiv(["cs.CL", "cs.LG"], fetch_text, limiter, store, max_results=25) == 0
    assert store.count() == 3 and limiter.waits == 2


def test_collect_hn_builds_the_url_and_retries():
    store, urls, slept = Store(), [], []
    answers = [
        TimeoutError("slow"),
        TimeoutError("slow"),
        {
            "hits": [
                {"objectID": "1", "title": "A", "url": "https://a.example/"},
                {"objectID": "2", "title": "B"},
            ]
        },
    ]

    def fetch_json(url):
        urls.append(url)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    assert collect_hn("small models", fetch_json, store, attempts=3, delay=0.5, sleep=slept.append) == 2
    assert urls == ["https://hn.algolia.com/api/v1/search_by_date?tags=story&query=small+models"] * 3
    assert slept == [0.5, 1.0]
    assert store.count() == 2


def test_collect_feeds_one_bad_feed_does_not_stop_the_others():
    store = Store()
    pages = {
        "https://good.example/feed": RSS,
        "https://broken.example/feed": "<rss><channel>",
        "https://again.example/feed": RSS,
    }

    def fetch_text(url):
        if url == "https://down.example/feed":
            raise OSError("connection refused")
        return pages[url]

    result = collect_feeds(
        [
            "https://good.example/feed",
            "https://down.example/feed",
            "https://broken.example/feed",
            "https://again.example/feed",
        ],
        fetch_text,
        store,
    )
    assert result == {
        "https://good.example/feed": 2,
        "https://down.example/feed": "error: OSError",
        "https://broken.example/feed": "error: ValueError",
        "https://again.example/feed": 2,
    }
    assert list(result) == [
        "https://good.example/feed",
        "https://down.example/feed",
        "https://broken.example/feed",
        "https://again.example/feed",
    ]
    assert sorted(i.url for i in store.all()) == [
        "https://again.example/1",
        "https://again.example/2",
        "https://good.example/1",
        "https://good.example/2",
    ]
