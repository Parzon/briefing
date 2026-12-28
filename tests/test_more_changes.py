from briefing.changes import Change, compare, compare_pages, html_blocks, similarity, volatile_key

# ---------------------------------------------------------------- html_blocks


def test_pieces_join_without_added_spaces():
    assert html_blocks("<p>Sub<em>scri</em>be<!-- promo -->rs: <a href='/x'>join</a>!</p>") == [
        "Subscribers: join!"
    ]


def test_stray_angle_brackets_and_entities_stay_in_one_block():
    assert html_blocks("<p>if a < b &amp;&amp; c > d then &quot;ok&quot;&#x21;</p>") == [
        'if a < b && c > d then "ok"!'
    ]


def test_nbsp_and_all_whitespace_collapse():
    assert html_blocks("<h2>\n  Ten&nbsp;&nbsp;&nbsp;seats per\r\n team </h2>") == ["Ten seats per team"]


def test_text_outside_tags_and_repeats_are_kept():
    assert html_blocks("lead<p>same</p>middle<p>same</p>end") == ["lead", "same", "middle", "same", "end"]


def test_br_hr_and_table_cells_split_blocks():
    html = "<p>one<br>two<br/>three<hr>four</p><table><tr><th>Plan<th>Seats<tr><td>Team<td>10</table>"
    assert html_blocks(html) == ["one", "two", "three", "four", "Plan", "Seats", "Team", "10"]


def test_skip_tags_include_script_with_markup_inside():
    html = (
        '<script>document.write("<p>fake</p>")</script><noscript><p>Enable JS</p></noscript>'
        "<form><label>Email</label><button>Go</button></form><aside>Ads</aside><svg><text>Logo</text></svg>"
        "<p>Real text</p>"
    )
    assert html_blocks(html) == ["Real text"]


def test_class_names_match_whole_tokens_ignoring_case():
    html = (
        '<li class="menu-item">Docs</li><li class="main-nav">API</li><div class="x  NAVBAR">hidden</div>'
        '<div class="Cookie-Banner">accept</div><p class="navigation">kept</p>'
    )
    assert html_blocks(html) == ["Docs", "API", "kept"]
    assert html_blocks('<DIV CLASS="SR-ONLY">a</DIV><P>b<BR>c</P><SCRIPT>x()</SCRIPT>') == ["b", "c"]


def test_roles_aria_hidden_and_inline_style():
    html = (
        '<div role=" Banner ">top</div><div role="main">body</div><span aria-hidden=" TRUE ">x</span>'
        '<p aria-hidden="false">shown</p><p style="color:red; DISPLAY : none">gone</p>'
        '<p style="visibility:\thidden">gone too</p><p style="visibility: visible">seen</p>'
    )
    assert html_blocks(html) == ["body", "shown", "seen"]


def test_hidden_inline_element_inside_a_block():
    assert html_blocks("<p>Now <s hidden>$99</s><b>$79</b> only</p>") == ["Now $79 only"]


def test_end_tag_closes_unclosed_hidden_child():
    assert html_blocks("<div><nav><a>Home</a></div><p>After</p>") == ["After"]
    assert html_blocks("<section><span hidden>secret<p>still hidden</section>visible") == ["visible"]


def test_unmatched_end_tags_are_ignored_but_still_split():
    assert html_blocks("</nav></footer>alpha</div>beta</span>gamma") == ["alpha", "betagamma"]


def test_unclosed_hidden_element_hides_the_rest():
    assert html_blocks("<p>first</p><footer>Contact<p>more</p><p>and more") == ["first"]


def test_auto_close_only_for_same_innermost_tag():
    assert html_blocks('<ul><li class="menu">Home<li>Pricing<li>Docs</ul>') == ["Pricing", "Docs"]
    assert html_blocks('<ul><li class="menu"><b>Home<li>Pricing</ul><p>Next</p>') == ["Next"]
    # dd does not close dt (different names), so Y sits inside the hidden dt
    assert html_blocks("<dl><dt>Term<dd>Meaning<dt hidden>X<dd>Y</dl><p>Z</p>") == ["Term", "Meaning", "Z"]


def test_self_closing_tags_open_and_close_at_once():
    assert html_blocks("<div/>first<nav/>second<span/>third") == ["first", "secondthird"]


# ---------------------------------------------------------------- volatile_key and similarity


def test_volatile_key_patterns():
    assert volatile_key("Released 2026-12-28 10:00+05:30 and 2027-01-02") == "Released <date> and <date>"
    assert volatile_key("On 3 December 2026 at 09:05:59, an hour ago") == "On <date> at <time>, <ago>"
    assert volatile_key("Sept. 30th, 2026 - 7:45 AM - one day ago") == "<date> - <time> - <ago>"
    assert (
        volatile_key("1.2k Stars, 5 reviewers, 12 Comments, v2 now")
        == "<n> Stars, 5 reviewers, <n> Comments, v2 now"
    )


def test_similarity_uses_volatile_keys_and_lower_case():
    assert similarity("Seen 10 views TODAY", "seen 99 views today") == 1.0
    assert similarity("a b c d", "a b x y") == 2 / 6
    assert similarity("   ", "") == 0.0


# ---------------------------------------------------------------- compare


def test_duplicates_match_by_occurrence():
    old = ["Free trial", "Contact us", "Free trial"]
    new = ["Contact us", "Free trial"]
    assert compare(old, new) == [Change("removed", "Free trial", None, 2, None)]
    assert compare(new, old) == [Change("added", None, "Free trial", None, 2)]


def test_moved_and_volatile_together_is_not_a_change():
    old = ["Pricing table", "Updated Dec 1, 2026", "Team plan"]
    new = ["Team plan", "Updated Dec 28, 2026", "Pricing table"]
    assert compare(old, new) == []


def test_real_change_next_to_volatile_reports_original_text():
    old = ["Pro: $25 per month, updated 2026-12-01"]
    new = ["Pro: $29 per month, updated 2026-12-28"]
    assert compare(old, new) == [Change("changed", old[0], new[0], 0, 0)]
    assert compare(["Free Plan"], ["FREE PLAN"]) == [Change("changed", "Free Plan", "FREE PLAN", 0, 0)]


def test_threshold_is_inclusive():
    assert compare(["a b c"], ["a b d"]) == [Change("changed", "a b c", "a b d", 0, 0)]  # 2/4
    assert compare(["a b c"], ["a b d e"]) == [
        Change("added", None, "a b d e", None, 0),  # 2/5
        Change("removed", "a b c", None, 0, None),
    ]


def test_greedy_pairs_best_similarity_first():
    old = ["plan pro monthly price", "plan pro yearly price"]
    new = ["plan pro yearly price fifty"]
    # old0-new0: 3/6 = 0.5 (a candidate); old1-new0: 4/5 -> old1 wins although old0 comes first
    assert compare(old, new) == [
        Change("changed", old[1], new[0], 1, 0),
        Change("removed", old[0], None, 0, None),
    ]


def test_similarity_ties_go_to_lower_old_then_lower_new_index():
    old = ["red apple pie", "red apple tart"]
    new = ["red apple cake", "red apple cake"]
    # every pair is 2/4 = 0.5
    assert [(c.kind, c.old_index, c.new_index) for c in compare(old, new)] == [
        ("changed", 0, 0),
        ("changed", 1, 1),
    ]
    old = ["red apple pie"]
    assert [(c.kind, c.old_index, c.new_index) for c in compare(old, new)] == [
        ("changed", 0, 0),
        ("added", None, 1),
    ]


def test_result_order_mixes_changed_and_added_by_new_index():
    old = ["keep one", "price is 10 euro", "dropped block", "keep two"]
    new = ["brand new top", "keep one", "keep two", "price is 12 euro", "another new"]
    assert [(c.kind, c.old_index, c.new_index) for c in compare(old, new)] == [
        ("added", None, 0),
        ("changed", 1, 3),
        ("added", None, 4),
        ("removed", 2, None),
    ]


def test_empty_inputs():
    assert compare([], []) == []
    assert compare([], ["x"]) == [Change("added", None, "x", None, 0)]
    assert compare(["x"], []) == [Change("removed", "x", None, 0, None)]


def test_compare_pages_ignores_chrome_and_counters():
    old = (
        '<html><body><nav class="navbar">Home | Blog</nav><h1>Changelog</h1>'
        "<p>v2.3 adds dark mode</p><p>2,031 downloads</p><footer>Contact</footer></body></html>"
    )
    new = (
        '<html><body><nav class="navbar">Home | Blog | Jobs</nav><h1>Changelog</h1>'
        "<p>v2.4 adds offline sync</p><p>v2.3 adds dark mode</p><p>2,510 downloads</p>"
        "<footer>Contact us</footer></body></html>"
    )
    assert compare_pages(old, new) == [Change("added", None, "v2.4 adds offline sync", None, 1)]
