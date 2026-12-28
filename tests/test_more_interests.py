import pytest

from briefing.interests import Entry, InterestsError, Profile, Topic, parse_interests, score
from briefing.models import Item


def item(title, summary=""):
    return Item(source="hn", url="https://news.example/1", title=title, summary=summary)


def entries(profile, index=0):
    return profile.topics[index].entries


# ---------- parsing: comments ----------


def test_multiline_comment_keeps_line_numbers():
    text = '<!-- a\nlong\ncomment -->\n# Topic\n- ok\n- "unclosed\n'
    with pytest.raises(InterestsError) as info:
        parse_interests(text)
    assert info.value.line == 6


def test_comment_inside_line_and_unterminated_comment():
    text = (
        "# Models <!-- note --> (x3)\n"
        "- alpha <!-- start\n"
        "- beta\n"
        "end --> - gamma\n"
        "- delta <!-- never closed\n"
        "- epsilon\n"
        "# Ghost\n"
    )
    profile = parse_interests(text)
    assert profile == Profile(
        topics=(
            Topic(
                "Models",
                3.0,
                (Entry("alpha", False, 1.0), Entry("gamma", False, 1.0), Entry("delta", False, 1.0)),
            ),
        )
    )


def test_comment_inside_quotes_is_still_a_comment():
    profile = parse_interests('# T\n- "neural <!-- x --> network"\n')
    assert entries(profile) == (Entry("neural network", True, 1.0),)


# ---------- parsing: headings ----------


def test_repeated_heading_continues_topic_case_insensitively():
    text = (
        "# Agents (x2)\n- tool use\n"
        "# Other\n- misc\n"
        "### AGENTS\n- planning\n"
        "# agents (x5)\n- memory\n"
        "# Avoid\n- spam\n# avoid (x4)\n- ads\n"
    )
    profile = parse_interests(text)
    assert [t.name for t in profile.topics] == ["Agents", "Other"]
    agents = profile.topics[0]
    assert agents.weight == 5.0
    assert agents.entries == (
        Entry("tool use", False, 1.0),
        Entry("planning", False, 1.0),
        Entry("memory", False, 1.0),
    )
    assert profile.avoid == Topic("Avoid", 4.0, (Entry("spam", False, 1.0), Entry("ads", False, 1.0)))


def test_repeat_without_weight_keeps_weight_and_names_are_collapsed():
    profile = parse_interests("##   Large    Models   (X 2.5)\n- a\n# large models\n- b\n")
    assert profile.topics == (Topic("Large Models", 2.5, (Entry("a", False, 1.0), Entry("b", False, 1.0))),)


def test_heading_without_name_is_an_error():
    for text, line in (("# A\n- a\n#\n", 3), ("# A\n\n## (x3)\n- b\n", 3)):
        with pytest.raises(InterestsError) as info:
            parse_interests(text)
        assert info.value.line == line


def test_heading_without_bullets_scores_zero():
    profile = parse_interests("# Empty\n# Full\n- rag\n")
    result = score(item("RAG"), profile)
    assert result.topics == {"Empty": 0.0, "Full": pytest.approx(2.0)}
    assert result.matched == {"Full": ("rag",)}


# ---------- parsing: weights ----------


def test_weight_forms():
    profile = parse_interests("# T\n- a (x2)\n- b (X 0.25)\n- c (x10.5)\n- python (xml)\n- d (x2) more\n")
    assert entries(profile) == (
        Entry("a", False, 2.0),
        Entry("b", False, 0.25),
        Entry("c", False, 10.5),
        Entry("python (xml)", False, 1.0),
        Entry("d (x2) more", False, 1.0),
    )


def test_bad_weights_are_errors():
    for bad in ("(x0)", "(x)", "(x-1)", "(x.5)", "(x 1.)", "(x0.0)", "(x1+1)"):
        with pytest.raises(InterestsError) as info:
            parse_interests(f"# T\n- ok\n- word {bad}\n")
        assert info.value.line == 3, bad


# ---------- parsing: bullets ----------


def test_commas_quotes_and_weight_inside_quotes():
    profile = parse_interests('# T\n- "retrieval, augmented", rag , ,  "speech (x2)" \n- "a , b", c (x3)\n')
    assert entries(profile) == (
        Entry("retrieval, augmented", True, 1.0),
        Entry("rag", False, 1.0),
        Entry("speech (x2)", True, 1.0),
        Entry("a , b", True, 3.0),
        Entry("c", False, 3.0),
    )


def test_quote_errors():
    for bad in ('- "unclosed, x', '- ab"c', '- "abc" def', '- "a"b"', '- ""', '- "   "'):
        with pytest.raises(InterestsError) as info:
            parse_interests(f"# T\n{bad}\n")
        assert info.value.line == 2, bad


def test_empty_bullets_and_keywords_without_words_are_errors():
    for bad in ("-", "*", "- ,", "- , ,", "- (x2)", "- ++", "- rag, --"):
        with pytest.raises(InterestsError) as info:
            parse_interests(f"# T\n- fine\n{bad}\n")
        assert info.value.line == 3, bad


def test_lines_that_are_not_bullets_are_ignored():
    profile = parse_interests("# T\n---\n-not a bullet\n*emphasis*\n+ plus\n-\tTabbed\n  * indented \n")
    assert entries(profile) == (Entry("Tabbed", False, 1.0), Entry("indented", False, 1.0))


def test_duplicates_keep_first_text_and_largest_weight():
    text = (
        '# T\n- Tool-Calling\n- other\n- tool   calling (x3)\n- "Tool Calling"\n'
        '# U\n- tool calling (x2)\n# t\n- TOOL_CALLING (x1.5)\n- "tool  calling" (x4)\n'
    )
    profile = parse_interests(text)
    assert entries(profile, 0) == (
        Entry("Tool-Calling", False, 3.0),
        Entry("other", False, 1.0),
        Entry("Tool Calling", True, 4.0),
    )
    assert entries(profile, 1) == (Entry("tool calling", False, 2.0),)


def test_crlf_line_endings():
    profile = parse_interests("# T (x2)\r\n- a\r\n\r\n- b (x3)\r\n")
    assert profile.topics == (Topic("T", 2.0, (Entry("a", False, 1.0), Entry("b", False, 3.0))),)


# ---------- matching ----------


def test_keyword_ignores_punctuation_including_underscore():
    profile = parse_interests("# T\n- tool-calling\n- gpt 4\n")
    assert score(item("tool_calling works"), profile).matched == {"T": ("tool-calling",)}
    assert score(item("TOOL CALLING"), profile).total == pytest.approx(2.0)
    assert score(item("GPT-4 is out"), profile).matched == {"T": ("gpt 4",)}
    assert score(item("toolcalling with gpt4"), profile).total == 0.0


def test_phrase_punctuation_is_exact_and_boundaries_checked():
    profile = parse_interests('# T\n- "tool-calling"\n')
    assert score(item("Tool calling"), profile).total == 0.0
    assert score(item("Better Tool-Calling!"), profile).total == pytest.approx(2.0)
    assert score(item("multitool-calling"), profile).total == 0.0


def test_phrase_tries_later_occurrences():
    profile = parse_interests('# T\n- "ai"\n')
    assert score(item("Painting with AI"), profile).total == pytest.approx(2.0)
    assert score(item("Painting, maintained"), profile).total == 0.0


def test_phrase_with_punctuation_at_its_edges():
    profile = parse_interests('# T\n- "c++"\n')
    assert score(item("Why C++, really"), profile).total == pytest.approx(2.0)
    assert score(item("Notes", "end with c++"), profile).total == pytest.approx(1.0)
    assert score(item("C++20 modules"), profile).total == 0.0
    assert score(item("abc++ lib"), profile).total == 0.0


def test_case_folding_is_full_casefold():
    profile = parse_interests('# T\n- straße\n- "GROSSE Daten"\n')
    result = score(item("STRASSE", "Große daten"), profile)
    assert result.matched == {"T": ("straße", "GROSSE Daten")}
    assert result.total == pytest.approx(3.0)


def test_title_and_summary_are_matched_separately():
    profile = parse_interests('# T\n- "neural network"\n- deep learning\n')
    assert score(item("A new neural", "network for deep"), profile).total == 0.0
    assert score(item("Learning deep", "learning"), profile).total == 0.0


def test_title_and_summary_match_counts_once_at_title_value():
    profile = parse_interests('# T (x3)\n- rag (x2)\n- "vector db"\n')
    result = score(item("RAG with a vector DB", "rag and a vector  db again"), profile)
    assert result.total == pytest.approx(2 * 2 * 3 + 2 * 1 * 3)


def test_entry_in_two_topics_counts_in_each_and_avoid_weights_multiply():
    profile = parse_interests(
        '# A\n- rust\n# B (x2)\n- rust (x1.5)\n# Avoid (x2)\n- hype (x3)\n- "press release"\n'
    )
    result = score(item("Rust hype", "a press release about rust"), profile)
    assert result.topics == {"A": pytest.approx(2.0), "B": pytest.approx(6.0)}
    assert result.penalty == pytest.approx(2 * 3 * 2 + 1 * 1 * 2)
    assert result.avoided == ("hype", "press release")
    assert result.total == pytest.approx(8.0 - 14.0)


def test_matched_follows_entry_order_and_empty_profile():
    profile = parse_interests("# T\n- zeta\n- alpha\n- mid\n")
    result = score(item("alpha", "mid and zeta"), profile)
    assert result.matched == {"T": ("zeta", "alpha", "mid")}
    empty = score(item("anything"), parse_interests(""))
    assert (empty.total, empty.topics, empty.penalty, empty.matched, empty.avoided) == (0.0, {}, 0.0, {}, ())
