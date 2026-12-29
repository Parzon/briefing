"""What can be followed when it is heard once."""

import pytest

from briefing.ear import is_round, problems_for_the_ear, sentences, spoken_name, spoken_numbers


def test_sentences_end_at_stops_and_not_inside_names():
    assert sentences("Qwen3.5 runs. Does it? Yes, v1.2 does!") == [
        "Qwen3.5 runs.",
        "Does it?",
        "Yes, v1.2 does!",
    ]


def test_twenty_words_are_allowed_and_one_more_is_not():
    assert problems_for_the_ear("word " * 19 + "word.") == []
    (problem,) = problems_for_the_ear("word " * 20 + "word.")
    assert "has 21 words, 20 are allowed" in problem


@pytest.mark.parametrize(
    "text",
    [
        "A and B cost 3 and 4, respectively.",
        "The 95% CI is wide.",
        "It has tools, e.g. a shell.",
        "It rises by nine percentage points.",
        "We introduce a tool.",
        "It works (mostly).",
        "It is fast; it is small.",
        "Read and/or write.",
        "It ends",
        "It ends.\nTwice.",
        "It is\u200b here.",
    ],
)
def test_what_only_works_in_print(text):
    assert problems_for_the_ear(text)


@pytest.mark.parametrize(
    "text", ["Precise tools circle the formerly novelistic city.", "It costs little, etcetera."]
)
def test_words_that_only_look_like_them(text):
    assert problems_for_the_ear(text) == []


def test_the_numbers_a_listener_has_to_keep():
    text = "GPT-5 and Qwen3.5 solve one of about 60 percent, and three more."
    assert spoken_numbers(text) == ["60", "three"]


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("60", True),
        ("1,100", True),
        ("2.8", True),
        ("43 billion", True),
        ("three", True),
        ("1,109", False),
        ("0.461", False),
    ],
)
def test_round_numbers(number, expected):
    assert is_round(number) is expected


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("NumericBridge: Mitigating Numerical Discrepancies at Scale", "NumericBridge"),
        ("Memory in the Last Place: Stored Records", "Memory in the Last Place"),
        ("Show HN: AnkaCloud \u2013 Self-hosted coding agent", "AnkaCloud"),
        ("Can They Delete It? A Study", "Can They Delete It?"),
        ("zLLM: primitives (Apache-2.0", "zLLM"),
        ("Fine-Tuning Without Tears", "Fine-Tuning Without Tears"),
    ],
)
def test_a_name_has_no_subtitle(title, name):
    assert spoken_name(title) == name
