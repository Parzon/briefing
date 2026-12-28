from datetime import UTC, datetime

import pytest

from briefing.rss import clean_text, parse


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def test_clean_text_other():
    assert clean_text("a<br/>b &lt;tag&gt; &quot;q&quot;\n\n c") == 'a b <tag> "q" c'
    assert clean_text("   ") == ""


def test_rss_other_feed():
    feed = """<rss version="2.0"><channel>
      <item><title>One</title><link>  https://x.example/1  </link><guid isPermaLink="true">https://x.example/guid-1</guid>
            <pubDate>Tue, 05 Jan 2027 23:30:00 -0500</pubDate><description>plain &amp;lt;text&amp;gt;</description></item>
      <item><title>Two</title><guid isPermaLink="FALSE">not-a-link</guid></item>
      <item><title>Three</title><link></link><guid>https://x.example/3</guid></item>
      <item><description>no title at all</description><link>https://x.example/4</link></item>
      <item><title>Five</title><link>five.html</link></item>
      <item><title>Dup of three</title><link>https://x.example/3</link></item>
    </channel></rss>"""
    items = parse(feed, "https://x.example/blog/feed")
    assert [(i.title, i.url) for i in items] == [
        ("One", "https://x.example/1"),
        ("Three", "https://x.example/3"),
        ("Five", "https://x.example/blog/five.html"),
    ]
    assert items[0].published == utc(2027, 1, 6, 4, 30)
    assert items[0].external_id == "https://x.example/guid-1"
    assert items[0].summary == "plain <text>"
    assert items[1].external_id == "https://x.example/3" and items[1].published is None


def test_atom_other_feed():
    feed = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>&lt;em&gt;Styled&lt;/em&gt; title</title><link href="https://a.example/1"/><updated>2027-01-05T00:00:00+05:30</updated>
             <summary>   </summary><content>Real text here</content></entry>
      <entry><title>No date</title><link rel="alternate" type="text/html" href="https://a.example/2"/><id>urn:2</id></entry>
      <entry><title>Bad date</title><link href="https://a.example/3"/><published>soon</published></entry>
      <entry><title></title><link href="https://a.example/4"/></entry>
    </feed>"""
    a, b, c = parse(feed)
    assert (a.title, a.summary, a.external_id) == ("Styled title", "Real text here", "")
    assert a.published == utc(2027, 1, 4, 18, 30)
    assert (b.url, b.external_id, b.published) == ("https://a.example/2", "urn:2", None)
    assert c.published is None


def test_empty_and_wrong_documents():
    assert parse('<rss version="2.0"><channel></channel></rss>') == []
    assert parse('<feed xmlns="http://www.w3.org/2005/Atom"/>') == []
    assert parse("<opml/>") == []
    with pytest.raises(ValueError):
        parse("")
