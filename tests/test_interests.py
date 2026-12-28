import pytest

from briefing.interests import Entry, InterestsError, Profile, Topic, parse_interests, score
from briefing.models import Item

SAMPLE = """\
<!-- my interests -->
# Small models (x2)
- slm, "small language model"
- distillation (x1.5)
Prose lines like this one are ignored.

## Retrieval
* rag
- "vector database"

# Avoid
- crypto
- "sponsored post" (x3)
"""


def item(title, summary=""):
    return Item(source="rss", url="https://example.com/x", title=title, summary=summary)


def test_parse_sample():
    profile = parse_interests(SAMPLE)
    assert profile == Profile(
        topics=(
            Topic(
                "Small models",
                2.0,
                (
                    Entry("slm", False, 1.0),
                    Entry("small language model", True, 1.0),
                    Entry("distillation", False, 1.5),
                ),
            ),
            Topic("Retrieval", 1.0, (Entry("rag", False, 1.0), Entry("vector database", True, 1.0))),
        ),
        avoid=Topic("Avoid", 1.0, (Entry("crypto", False, 1.0), Entry("sponsored post", True, 3.0))),
    )


def test_no_avoid_section_and_blank_lines():
    profile = parse_interests("\n\n# Agents\n\n- tool use\n\n")
    assert profile.avoid is None
    assert profile.topics == (Topic("Agents", 1.0, (Entry("tool use", False, 1.0),)),)


def test_docstring_example():
    profile = parse_interests('# Agents (x2)\n- tool use, "function calling" (x3)\n')
    assert profile == Profile(
        topics=(Topic("Agents", 2.0, (Entry("tool use", False, 3.0), Entry("function calling", True, 3.0))),),
        avoid=None,
    )
    result = score(item("Function calling for tool use"), profile)
    assert result.total == pytest.approx(24.0)
    assert result.topics == {"Agents": pytest.approx(24.0)}
    assert result.matched == {"Agents": ("tool use", "function calling")}
    assert result.penalty == 0.0
    assert result.avoided == ()


def test_bullet_before_heading_is_an_error_with_line_number():
    with pytest.raises(InterestsError) as info:
        parse_interests("intro text\n\n- orphan\n# Topic\n")
    assert info.value.line == 3


def test_bad_weight_is_an_error():
    with pytest.raises(InterestsError) as info:
        parse_interests("# Topic\n- fine\n- broken (x0)\n")
    assert info.value.line == 3


def test_title_match_worth_more_than_summary_match():
    profile = parse_interests("# T\n- rag\n")
    assert score(item("RAG in practice"), profile).total == pytest.approx(2.0)
    assert score(item("In practice", "We use rag here."), profile).total == pytest.approx(1.0)
    assert score(item("Nothing", "Nothing either"), profile).total == pytest.approx(0.0)


def test_keyword_is_whole_word_and_case_folded():
    profile = parse_interests("# T\n- rag\n")
    assert score(item("Drag and drop", "fragile"), profile).total == 0.0
    assert score(item("Rag, again"), profile).total == pytest.approx(2.0)


def test_phrase_matches_across_collapsed_whitespace():
    profile = parse_interests('# T\n- "small language model"\n')
    result = score(item("News", "A small\n   language  model was released."), profile)
    assert result.total == pytest.approx(1.0)


def test_each_keyword_counted_once():
    profile = parse_interests("# T\n- rag\n")
    result = score(item("RAG rag Rag", "rag rag rag"), profile)
    assert result.total == pytest.approx(2.0)


def test_avoid_section_gives_a_penalty_and_total_can_be_negative():
    profile = parse_interests(SAMPLE)
    result = score(item("Sponsored post: crypto for RAG"), profile)
    assert result.topics == {"Small models": 0.0, "Retrieval": pytest.approx(2.0)}
    assert result.penalty == pytest.approx(8.0)  # 2*3 for the phrase + 2*1 for crypto
    assert result.total == pytest.approx(-6.0)
    assert result.avoided == ("crypto", "sponsored post")


def test_breakdown_lists_every_topic_in_profile_order():
    profile = parse_interests(SAMPLE)
    result = score(item("Distillation of a small language model", "Uses a vector database."), profile)
    assert list(result.topics) == ["Small models", "Retrieval"]
    assert result.topics["Small models"] == pytest.approx(2 * (2 * 1.0) + 2 * (2 * 1.5))
    assert result.topics["Retrieval"] == pytest.approx(1.0)
    assert result.matched == {
        "Small models": ("small language model", "distillation"),
        "Retrieval": ("vector database",),
    }
    assert result.total == pytest.approx(11.0)
