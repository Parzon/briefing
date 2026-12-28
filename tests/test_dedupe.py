from briefing.dedupe import arxiv_id, canonical_url, dedupe, normalize_title
from briefing.models import Item


def test_canonical_url_examples():
    assert (
        canonical_url("HTTP://WWW.Example.com/Path/?utm_source=x&b=2&a=1#frag")
        == "https://example.com/Path?a=1&b=2"
    )
    assert canonical_url("https://example.com") == "https://example.com/"
    assert canonical_url("https://example.com/") == "https://example.com/"
    assert canonical_url("https://example.com/a/b/") == "https://example.com/a/b"
    assert canonical_url("https://ex.com/p?ref=hn&id=5&fbclid=zz") == "https://ex.com/p?id=5"


def test_arxiv_id_examples():
    assert arxiv_id("https://arxiv.org/abs/2612.01234v3") == "2612.01234"
    assert arxiv_id("http://arxiv.org/pdf/2612.01234") == "2612.01234"
    assert arxiv_id("https://arxiv.org/pdf/2612.01234v1.pdf") == "2612.01234"
    assert arxiv_id("https://huggingface.co/papers/2612.01234") == "2612.01234"
    assert arxiv_id("https://arxiv.org/abs/hep-th/9901001v1") == "hep-th/9901001"
    assert arxiv_id("https://example.com/abs/2612.01234") is None
    assert arxiv_id("not a url") is None


def test_normalize_title():
    assert normalize_title("  Tool-Calling: A  Study!  ") == "tool calling a study"


def item(source, url, title, points=0, external_id=""):
    return Item(source=source, url=url, title=title, points=points, external_id=external_id)


def test_same_page_with_tracking_parameters_is_one():
    out = dedupe(
        [
            item("rss", "https://example.com/post/", "Post", 1),
            item("hn", "http://www.example.com/post?utm_medium=x", "Post again", 50),
        ]
    )
    assert len(out) == 1
    assert out[0].source == "rss"
    assert out[0].points == 50


def test_same_arxiv_paper_from_three_places_is_one():
    out = dedupe(
        [
            item("arxiv", "https://arxiv.org/abs/2612.01234", "Small Models", external_id="2612.01234"),
            item("hn", "https://arxiv.org/pdf/2612.01234v2", "Small models paper", 120),
            item("hf", "https://huggingface.co/papers/2612.01234", "Small Models (HF)", 30),
        ]
    )
    assert [i.source for i in out] == ["arxiv"]
    assert out[0].points == 120


def test_identical_long_titles_merge_but_short_ones_do_not():
    out = dedupe(
        [
            item("rss", "https://a.example/1", "Announcing Version Two of the Library"),
            item("rss", "https://b.example/2", "announcing version two of the library!"),
            item("rss", "https://a.example/3", "Release notes"),
            item("rss", "https://b.example/4", "Release notes"),
        ]
    )
    assert [i.url for i in out] == ["https://a.example/1", "https://a.example/3", "https://b.example/4"]


def test_different_things_stay_apart_and_keep_order():
    items = [
        item("rss", "https://a.example/1", "A long title about the first thing"),
        item("rss", "https://a.example/2", "A long title about the second thing"),
        item("arxiv", "https://arxiv.org/abs/2612.00002", "Paper", external_id="2612.00002"),
        item("arxiv", "https://arxiv.org/abs/2612.00003", "Paper", external_id="2612.00003"),
    ]
    assert [i.url for i in dedupe(items)] == [i.url for i in items]
