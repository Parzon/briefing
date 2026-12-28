from briefing.changes import Change, compare, compare_pages, html_blocks, similarity, volatile_key

PAGE_V1 = """<!doctype html>
<html><head><title>Acme pricing</title><style>p { color: red }</style><script>track("v1")</script></head>
<body>
<header><a href="/">Acme</a></header>
<nav><ul><li>Home<li>Pricing<li>Blog</ul></nav>
<main>
<h1>Plans &amp; pricing</h1>
<p>Starter plan: <b>$10</b> per month.</p>
<p>Pro plan: $25 per month.</p>
<p>Updated 2026-12-01 &middot; 1,204 views</p>
<ul><li>Email support<li>API access</ul>
</main>
<footer>&copy; 2026 Acme</footer>
</body></html>"""

PAGE_V2 = """<!doctype html>
<html><head><title>Acme pricing</title><script>track("v2")</script></head>
<body>
<header><a href="/">Acme</a></header>
<nav><ul><li>Home<li>Pricing<li>Blog<li>Careers</ul></nav>
<main>
<h1>Plans &amp; pricing</h1>
<p>Starter plan: <b>$12</b> per month.</p>
<p>Updated 2026-12-28 &middot; 1,377 views</p>
<ul><li>Email support<li>SSO for teams</ul>
<p>Pro plan: $25 per month.</p>
</main>
<footer>&copy; 2026 Acme</footer>
</body></html>"""


def test_blocks_skip_head_scripts_and_page_chrome():
    assert html_blocks(PAGE_V1) == [
        "Plans & pricing",
        "Starter plan: $10 per month.",
        "Pro plan: $25 per month.",
        "Updated 2026-12-01 · 1,204 views",
        "Email support",
        "API access",
    ]


def test_entities_and_whitespace_are_cleaned():
    assert html_blocks("<p>  Fish&nbsp;&amp;\n\t<i>Chips</i>  </p>") == ["Fish & Chips"]


def test_inline_tags_join_and_block_tags_split():
    assert html_blocks("<div>Hel<b>lo</b> world<p>Next</p>tail</div>") == ["Hello world", "Next", "tail"]


def test_unclosed_list_items():
    assert html_blocks("<ul><li>One<li>Two</ul><p>Three") == ["One", "Two", "Three"]


def test_hidden_elements_are_skipped():
    html = '<p hidden>a</p><p class="note sr-only">b</p><div role="navigation">c</div><p>d</p>'
    assert html_blocks(html) == ["d"]


def test_volatile_key_examples():
    assert volatile_key("Updated 2026-12-28T09:30:00Z, 1,204 views") == "Updated <date>, <n> views"
    assert volatile_key("Posted Dec 3, 2026 at 10:30 pm, 3 hours ago") == "Posted <date> at <time>, <ago>"
    assert volatile_key("Pro plan: $25 per month.") == "Pro plan: $25 per month."


def test_similarity():
    assert similarity("Price: $10 per month", "price: $12 per month") == 3 / 5
    assert similarity("a b", "c d") == 0.0


def test_added_removed_and_changed():
    old = ["Intro", "Starter plan: $10 per month.", "Legacy plan"]
    new = ["Intro", "Starter plan: $12 per month.", "Team plan with SSO"]
    assert compare(old, new) == [
        Change("changed", "Starter plan: $10 per month.", "Starter plan: $12 per month.", 1, 1),
        Change("added", None, "Team plan with SSO", None, 2),
        Change("removed", "Legacy plan", None, 2, None),
    ]


def test_moved_blocks_are_not_changes():
    assert compare(["a one", "b two", "c three"], ["c three", "a one", "b two"]) == []


def test_volatile_only_differences_are_ignored():
    assert compare(["Last updated 2026-12-01, 10 views"], ["Last updated 2026-12-28, 97 views"]) == []


def test_order_is_new_page_order_then_removed():
    old = ["gone one", "same", "gone two"]
    new = ["fresh one", "same", "fresh two"]
    assert [(c.kind, c.old_index, c.new_index) for c in compare(old, new)] == [
        ("added", None, 0),
        ("added", None, 2),
        ("removed", 0, None),
        ("removed", 2, None),
    ]


def test_compare_pages_end_to_end():
    assert compare_pages(PAGE_V1, PAGE_V2) == [
        Change("changed", "Starter plan: $10 per month.", "Starter plan: $12 per month.", 1, 1),
        Change("added", None, "SSO for teams", None, 4),
        Change("removed", "API access", None, 5, None),
    ]
