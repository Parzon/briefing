"""Every wording is checked against its source; these are the ways in which a model gets it wrong."""

import pytest

from briefing.facts import unknown_facts

SOURCE = (
    "Memory in the Last Place: Stored Records for Coding Agents. We test Qwen3.5-4B and GPT-5 on 1,625 issues of "
    "three projects. Success rises from 24 to 56 percent, cost falls by 40%, and 43B tokens are saved. "
    "A large language model by Müller's group at ETH Zürich reads twenty-five files; 7 of 30 runs failed."
)


@pytest.mark.parametrize(
    "wording",
    [
        "Coding agents with a memory solve 56 percent of the issues.",
        "The success rate went from 24 to 56 percent.",
        "It was tried on 1625 issues from 3 projects.",
        "It was tried on 1,625 issues from three projects.",
        "They saved 43 billion tokens.",
        "The agent reads 25 files. Seven of thirty runs failed.",
        "Qwen 3.5 and GPT-5 were tested. No LLM did it alone.",
        "However, Müller's team in Zürich found that one thing helps.",
        "The Qwens did well: AI agents, I think, need memory.",
        "Costs fall by forty percent.",
        "He says so. Testing it took long. Surprisingly, it works.",
        "Storing more records does not help.",  # another form of a word of the source
        "",
    ],
)
def test_true_to_the_source(wording):
    assert unknown_facts(wording, SOURCE) == []


@pytest.mark.parametrize(
    ("wording", "unknown"),
    [
        ("They saved 43 million tokens.", ["43 million"]),
        ("They saved 43 tokens.", ["43"]),
        ("Success rises to 57 percent.", ["57"]),
        ("They saved 25 percent.", ["25"]),  # 25 is a number of files, not a percentage
        ("Success rises to 5.6 percent.", ["5.6"]),
        ("It was tried on 16,250 issues.", ["16,250"]),
        ("Two projects were studied.", ["Two"]),
        ("It took thirty-five files.", ["thirty-five"]),
        ("Costs were halved, and half of the runs failed.", ["halved", "half"]),
        ("Thousands of issues were read.", ["Thousands"]),
        ("Google tested coding agents.", ["Google"]),
        ("The agents of Google and OpenAI failed.", ["Google", "OpenAI"]),
        ("It uses Qwen3.8.", ["3.8"]),
        ("An iPhone can run it.", ["iPhone"]),
        ("It was made in the US.", ["US"]),
        ("It works. Anthropic says so.", ["Anthropic"]),
        ("It says: Microsoft pays.", ["Microsoft"]),
        ("Boeing and Emily tried it. Reddit liked it.", ["Boeing", "Emily", "Reddit"]),
        ("The team at Storing AG failed.", ["Storing", "AG"]),  # only the first word of a sentence is excused
        ("“Claude” did it.", ["Claude"]),
    ],
)
def test_added_facts_are_named(wording, unknown):
    assert unknown_facts(wording, SOURCE) == unknown


@pytest.mark.parametrize(
    ("words", "value"),
    [
        ("two hundred", "200"),
        ("three thousand five hundred", "3500"),
        ("ninety-two", "92"),
        ("four billion", "4B"),
        ("nineteen", "19"),
    ],
)
def test_spelled_numbers(words, value):
    assert unknown_facts(f"There are {words} of them.", f"We count {value} things.") == []
    assert unknown_facts(f"There are {value} of them.", f"We count {words} things.") == []


def test_two_numbers_side_by_side_are_two_numbers():
    assert unknown_facts("It has two, three or four parts.", "It has 2, 3 or 4 parts.") == []
    assert unknown_facts("Two three.", "5") == ["Two", "three"]


def test_other_scripts_and_odd_text():
    assert unknown_facts("The word नमस्ते is in it.", "नमस्ते") == []
    assert unknown_facts("⁵ ½ 😀", "") == []


@pytest.mark.parametrize(
    ("wording", "is_fine"),
    [
        ("About 55 percent worked.", True),
        ("Nearly 60 percent worked.", True),
        ("More than 50 percent worked.", False),  # 56 is, but the word promises a value close above
        ("More than 55 percent worked.", True),
        ("Nearly 50 percent worked.", False),
        ("60 percent worked.", False),
        ("About 30 percent worked.", False),
        ("About half of them worked.", False),
        ("About a quarter of them worked at first.", True),
        ("A quarter of them worked at first.", False),
        ("About 1,600 issues were read.", True),
        ("Almost all 1,600 issues were read.", False),
    ],
)
def test_a_rounded_number_needs_a_word_that_says_so(wording, is_fine):
    assert (unknown_facts(wording, SOURCE) == []) is is_fine
