"""Hugging Face daily papers, OpenAlex, and what happens when a server says "too many requests"."""

from datetime import UTC, date, datetime, timedelta

import pytest
from world import DAY, PAPERS, World, meta

from briefing.collect import BACK_OFF_SECONDS, collect_hf, collect_openalex
from briefing.hf import papers_url, parse_papers
from briefing.models import PaperFacts
from briefing.openalex import most_cited_url, parse_works
from briefing.ratelimit import SlowDownError
from briefing.runner import EXIT_OK, EXIT_PARTIAL
from briefing.store import Store


def listed(number="2701.00001", votes=3, day="2027-01-04", **more):
    paper = {
        "id": number,
        "title": f"Paper\n {number}",
        "summary": "Line one\nline two",
        "publishedAt": "2026-12-30T00:00:00.000Z",
        "submittedOnDailyAt": f"{day}T00:00:00.000Z",
        "upvotes": votes,
    }
    return {"paper": paper | more}


def test_a_listed_paper():
    (paper,) = parse_papers(
        [
            listed(
                githubRepo="https://github.com/a/b.git",
                githubStars=7,
                projectPage="https://a.example",
                mediaUrls=["javascript:x", "https://cdn.example/film.mp4"],
            )
        ]
    )
    assert (paper.item.source, paper.item.url, paper.item.points) == (
        "hf",
        "https://arxiv.org/abs/2701.00001",
        3,
    )
    assert (paper.item.title, paper.item.summary) == ("Paper 2701.00001", "Line one line two")
    assert paper.item.published == datetime(2027, 1, 4, tzinfo=UTC)
    assert paper.facts == PaperFacts(
        "2701.00001",
        date(2027, 1, 4),
        3,
        "https://github.com/a/b",
        7,
        "https://a.example",
        "https://cdn.example/film.mp4",
    )


def test_odd_entries_are_left_out_and_odd_values_ignored():
    odd = [
        None,
        {},
        {"paper": 5},
        listed("../etc"),
        listed(title=None),
        listed(submittedOnDailyAt="x", publishedAt=None),
    ]
    assert parse_papers(odd) == []
    (paper,) = parse_papers(
        [
            listed(
                votes=True,
                githubRepo="https://evil.example/github.com/a/b",
                projectPage="ftp://x",
                mediaUrls="x",
            )
        ]
    )
    assert (paper.facts.votes, paper.facts.code_url, paper.facts.page_url, paper.facts.media_url) == (
        0,
        "",
        "",
        "",
    )
    with pytest.raises(ValueError, match="not a list"):
        parse_papers({"error": "x"})


def test_seven_finished_days_are_read_and_the_latest_votes_count(tmp_path):
    store = Store(str(tmp_path / "db"))
    votes = 3
    fetched = []

    def fetch(url):
        fetched.append(url)
        return [listed(votes=votes)] if "2027-01-04" in url else []

    assert collect_hf(DAY, fetch, store) == 1
    assert fetched == [papers_url(DAY - timedelta(days=back)) for back in range(1, 8)]
    votes = 90
    assert collect_hf(DAY + timedelta(days=1), fetch, store) == 0
    assert store.papers()["2701.00001"].votes == 90
    assert store.all()[0].points == 90


def test_the_same_paper_from_arxiv_and_hugging_face_is_one_entry(tmp_path):
    world = World()
    world.config["sources"].append({"name": "daily", "type": "hf"})
    invented = world.text
    world.text = lambda url: (
        ([listed(title="Alpha")] if "2027-01-04" in url else []) if "huggingface" in url else invented(url)
    )
    assert world.run(tmp_path)["exit_code"] == EXIT_OK
    assert meta(tmp_path)["sources"]["daily"] == 1
    assert sorted(item["title"] for item in meta(tmp_path)["items"]) == ["Alpha", "Beta", "Gamma"]


WORK = {
    "id": "https://openalex.org/W1",
    "doi": "https://doi.org/10.48550/arxiv.2601.00001",
    "display_name": "A  famous paper",
    "cited_by_count": 312,
    "abstract_inverted_index": {"small": [1], "A": [0], "model.": [2]},
}


def test_the_most_cited_papers():
    (item, other) = parse_works(
        {"results": [WORK, WORK | {"doi": "https://doi.org/10.1/x"}, WORK | {"doi": None}, "x"]}, DAY
    )
    assert item.url == "https://arxiv.org/abs/2601.00001"
    assert (item.title, item.summary, item.tags) == ("A famous paper", "A small model.", ("cited 312 times",))
    assert item.published.date() == DAY
    assert other.url == "https://doi.org/10.1/x"
    with pytest.raises(ValueError, match="no list"):
        parse_works([], DAY)
    assert "publication_year:2027" in most_cited_url(2027)


def test_the_most_cited_papers_are_asked_for_once_a_month(tmp_path):
    world = World()
    world.config["sources"].append({"name": "cited", "type": "openalex"})
    asked = []
    invented = world.text

    def text(url):
        if "openalex" not in url:
            return invented(url)
        asked.append(url)
        if len(asked) == 1:
            raise OSError("down")
        return {"results": [WORK]}

    world.text = text
    first = date(2027, 1, 29)
    assert world.run(tmp_path, first)["exit_code"] == EXIT_PARTIAL  # not done yet, so the next day asks again
    for days in (1, 2):
        world.run(tmp_path, first + timedelta(days=days))
    assert len(asked) == 2
    world.run(tmp_path, first + timedelta(days=3))  # the first of February
    assert len(asked) == 3
    assert collect_openalex(first, lambda url: {"results": [WORK]}, Store(str(tmp_path / "new"))) == 1


def test_too_many_requests_make_it_slower_not_louder(tmp_path):
    world = World()
    page = world.pages[PAPERS]
    slept = []
    answers = [SlowDownError(), SlowDownError(90.0), SlowDownError(10**6), page]

    def text(url):
        if url != PAPERS:
            return page if url == PAPERS else World.text(world, url)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    from briefing.collect import collect_arxiv

    class NoLimit:
        def wait(self):
            return 0.0

    store = Store(str(tmp_path / "db"))
    assert collect_arxiv(["cs.CL"], text, NoLimit(), store, sleep=slept.append) == 2
    assert slept == [BACK_OFF_SECONDS[0], 90.0, 600.0]

    def always(url):
        raise SlowDownError

    slept.clear()
    with pytest.raises(SlowDownError):
        collect_arxiv(["cs.CL"], always, NoLimit(), store, sleep=slept.append)
    assert slept == list(BACK_OFF_SECONDS)
