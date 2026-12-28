from briefing.dedupe import arxiv_id, canonical_url, dedupe, normalize_title
from briefing.models import Item


def test_more_urls():
    assert canonical_url("https://WWW.Site.ORG/a/?b=1&utm_campaign=z&a=2") == "https://site.org/a?a=2&b=1"
    assert canonical_url("http://site.org/x#top") == "https://site.org/x"
    assert canonical_url("https://site.org/CaseKept/") == "https://site.org/CaseKept"
    assert canonical_url("https://sub.www.site.org/") == "https://sub.www.site.org/"
    assert canonical_url("https://site.org/p?gclid=1") == "https://site.org/p"


def test_more_arxiv_ids():
    assert arxiv_id("https://arxiv.org/abs/2401.12345v12") == "2401.12345"
    assert arxiv_id("https://arxiv.org/pdf/math/0309136v2.pdf") == "math/0309136"
    assert arxiv_id("https://huggingface.co/papers/2401.12345") == "2401.12345"
    assert arxiv_id("https://huggingface.co/models/2401.12345") is None
    assert arxiv_id("https://arxiv.org/list/cs.CL/recent") is None


def test_more_titles():
    assert normalize_title("A1—B2") == "a1 b2"
    assert normalize_title("   ") == ""


def item(source, url, title, points=0, external_id=""):
    return Item(source=source, url=url, title=title, points=points, external_id=external_id)


def test_arxiv_item_matches_by_external_id_even_on_a_mirror_url():
    out = dedupe(
        [
            item("arxiv", "https://mirror.example/x", "First", 3, external_id="2612.00009"),
            item("hn", "https://arxiv.org/abs/2612.00009v1", "Second", 2),
        ]
    )
    assert len(out) == 1 and out[0].title == "First" and out[0].points == 3


def test_title_length_threshold_is_twenty():
    twenty = "abcde fghij klmno pq"  # 20 characters after normalising
    nineteen = "abcde fghij klmno p"  # 19
    assert len(twenty) == 20 and len(nineteen) == 19
    out = dedupe(
        [
            item("rss", "https://a.example/1", twenty),
            item("rss", "https://b.example/1", twenty.upper() + "!"),
            item("rss", "https://a.example/2", nineteen),
            item("rss", "https://b.example/2", nineteen),
        ]
    )
    assert [i.url for i in out] == ["https://a.example/1", "https://a.example/2", "https://b.example/2"]


def test_interleaved_duplicates_keep_first_and_highest_points():
    out = dedupe(
        [
            item("rss", "https://a.example/x", "One", 9),
            item("rss", "https://a.example/y", "Two", 1),
            item("hn", "https://www.a.example/x/", "One again", 4),
            item("hn", "https://a.example/y?utm_x=1", "Two again", 8),
            item("rss", "https://a.example/z", "Three", 0),
        ]
    )
    assert [(i.title, i.points) for i in out] == [("One", 9), ("Two", 8), ("Three", 0)]
