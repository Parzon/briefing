from datetime import UTC, datetime

import pytest

from briefing.rss import clean_text, parse

RSS = """<?xml version="1.0"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel>
  <title>Lab Notes</title>
  <link>https://lab.example/</link>
  <item>
    <title>First &amp;amp; foremost: &lt;b&gt;tool calling&lt;/b&gt;</title>
    <link>https://lab.example/posts/1</link>
    <guid isPermaLink="false">post-1</guid>
    <dc:creator>Someone</dc:creator>
    <pubDate>Mon, 28 Dec 2026 06:30:00 +0530</pubDate>
    <description><![CDATA[<p>Hello   <i>world</i>.</p><p>Second paragraph &amp; more.</p>]]></description>
  </item>
  <item>
    <title>Link comes from the guid</title>
    <guid>https://lab.example/posts/2</guid>
    <pubDate>28 Dec 2026 01:00:00 GMT</pubDate>
  </item>
  <item>
    <title>No usable link</title>
    <guid isPermaLink="false">post-3</guid>
  </item>
  <item>
    <title>Relative link and a bad date</title>
    <link>/posts/4</link>
    <pubDate>yesterday afternoon</pubDate>
  </item>
  <item>
    <title>   </title>
    <link>https://lab.example/posts/5</link>
  </item>
  <item>
    <title>Same link as the first one</title>
    <link>https://lab.example/posts/1</link>
  </item>
</channel>
</rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Releases</title>
  <entry>
    <id>tag:example,2026:r1</id>
    <title>v2.0 is out</title>
    <link rel="self" href="https://rel.example/api/r1"/>
    <link rel="alternate" href="https://rel.example/r1"/>
    <published>2026-12-27T22:00:00-08:00</published>
    <updated>2026-12-28T10:00:00Z</updated>
    <summary>Bug fixes.</summary>
  </entry>
  <entry>
    <id>tag:example,2026:r2</id>
    <title>v2.1 is out</title>
    <link href="r2"/>
    <updated>2026-12-28T12:00:00Z</updated>
    <content type="html">&lt;p&gt;Faster &amp;amp; smaller.&lt;/p&gt;</content>
  </entry>
  <entry>
    <id>tag:example,2026:r3</id>
    <title>Only a self link</title>
    <link rel="self" href="https://rel.example/api/r3"/>
  </entry>
</feed>"""


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def test_clean_text():
    assert (
        clean_text("<p>Hello   <i>world</i>.</p><p>Second &amp; more.</p>") == "Hello world . Second & more."
    )
    assert clean_text(None) == ""


def test_rss_items_kept_and_skipped():
    items = parse(RSS, "https://lab.example/feed.xml")
    assert [i.url for i in items] == [
        "https://lab.example/posts/1",
        "https://lab.example/posts/2",
        "https://lab.example/posts/4",
    ]
    assert all(i.source == "rss" for i in items)


def test_rss_fields():
    a, b, c = parse(RSS, "https://lab.example/feed.xml")
    assert a.title == "First & foremost: tool calling"
    assert a.summary == "Hello world . Second paragraph & more."
    assert a.published == utc(2026, 12, 28, 1, 0)
    assert a.external_id == "post-1"
    assert (
        b.published == utc(2026, 12, 28, 1, 0)
        and b.external_id == "https://lab.example/posts/2"
        and b.summary == ""
    )
    assert c.published is None and c.external_id == ""


def test_atom_entries():
    a, b = parse(ATOM, "https://rel.example/feed/")
    assert (a.url, a.title, a.summary, a.external_id) == (
        "https://rel.example/r1",
        "v2.0 is out",
        "Bug fixes.",
        "tag:example,2026:r1",
    )
    assert a.published == utc(2026, 12, 28, 6, 0)
    assert (b.url, b.summary) == ("https://rel.example/feed/r2", "Faster & smaller.")
    assert b.published == utc(2026, 12, 28, 12, 0)


def test_without_feed_url_links_stay_as_written():
    assert parse(RSS)[2].url == "/posts/4"


def test_unknown_document_and_bad_xml():
    assert parse("<html><body>not a feed</body></html>") == []
    with pytest.raises(ValueError):
        parse("<rss><channel><item></channel></rss>")
