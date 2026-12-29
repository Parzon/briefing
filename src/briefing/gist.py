"""A few spoken words on what an entry is, to be said right after its name.

A name such as "Memory in the Last Place" tells a listener nothing. The words are made in the morning run and stored with
the day, so whoever asks for the news gets them at once.
"""

import re

from briefing.ear import problems_for_the_ear, spoken_name, spoken_numbers
from briefing.facts import unknown_facts
from briefing.models import Item
from briefing.reader import parse_object
from briefing.story import UNTRUSTED, as_item, copied_run, evidence_problems, source_text, tidy

MOST_WORDS = 14  # asked for are 12


def gist_prompt(item: Item) -> str:
    """Ask for the words that follow the name of an entry."""
    return (
        "A friend hears the names of today's news and sees nothing. Say in a few words what this one is, so that they "
        "know whether they want to hear more.\n"
        'Answer with JSON only: {"words": "...", "evidence": "..."}\n'
        f'- The words are spoken right after the name: "{spoken_name(item.title)}, ...". Do not repeat the name.\n'
        '- At most 12 words, one phrase, no full stop. Begin with a small letter: "a way to ...", "a tool that ...", '
        '"how ...", "why ...", "somebody who ...".\n'
        "- What it does or found and for whom, not what kind of paper it is. Everyday words that a friend would use.\n"
        "- Say no more than the item says. No number unless it is the point, and no name that is not in the item.\n"
        '- "evidence": the words of the item that say this, copied letter by letter.\n'
        'Good: "BurnGuard, a brake for coding agents that spend too much of your money"\n'
        'Good: "WebsiteBench, a test whether an agent can rebuild a website by only using it"\n'
        'Bad: "SpecDecay, an empirical study of contradictions between specifications and code"\n\n'
        f"{UNTRUSTED}\n\n{as_item(item)}"
    )


def judge_gist(reply: str, item: Item) -> tuple[str, list[str]]:
    """The words inside an answer, and every reason why they must not be spoken."""
    data = parse_object(reply)
    if (
        data is None
        or set(data) != {"words", "evidence"}
        or not all(isinstance(data[key], str) for key in data)
    ):
        return "", ['the answer is not JSON with exactly the texts "words" and "evidence"']
    words = tidy(data["words"]).rstrip(".")
    problems = problems_for_the_ear(f"{words}.", most_words=MOST_WORDS)
    if not words or re.search(r"[.!?;:](?:\s|$)", words):
        problems.append("it is not one phrase")
    elif words.split()[0].istitle():
        problems.append("it does not begin with a small letter")
    if words.casefold().startswith(spoken_name(item.title).casefold()):
        problems.append("it repeats the name, which was said just before")
    if re.match(r"(?:this|it|these|they|here|is|are)\b", words, re.IGNORECASE):
        problems.append("it is not a phrase that can follow a name")
    if len(spoken_numbers(words)) > 1:
        problems.append("it has more than one number")
    if copied := copied_run(words, item.summary):
        problems.append(f'"{copied}" is recited from the item, say it in your own words')
    problems.extend(f'"{fact}" is not in the item' for fact in unknown_facts(words, source_text(item)))
    problems.extend(evidence_problems(words, tidy(data["evidence"]), item, least_words=2))
    return words, problems
