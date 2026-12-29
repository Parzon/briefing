"""The comparison of two orders gives numbers that can be checked by hand."""

import json
from datetime import UTC, datetime

import pytest

from briefing.__main__ import main
from briefing.compare import compare, judge, keyword_scores, read_labels
from briefing.models import Item
from briefing.store import Store


def item(number, title="x", source="arxiv", points=0):
    moment = datetime(2026, 12, 28, tzinfo=UTC)
    return Item(
        source=source, url=f"https://e.example/{number}", title=title, published=moment, points=points
    )


ITEMS = [item(number, "Small model" if number < 10 else "Other") for number in range(20)]
LABELS = {each.url: 2 if number < 5 else 1 if number < 10 else 0 for number, each in enumerate(ITEMS)}


def test_an_order_with_known_numbers():
    scores = {each.url: 100 - number for number, each in enumerate(ITEMS)}
    result = judge("known", scores, LABELS, ITEMS, per_source=3)
    assert result.strict == 0.5
    assert result.loose == 1.0
    assert result.ndcg == pytest.approx(1.0)
    assert result.strict_with_source_limit == pytest.approx(0.3)  # one source, so only three are picked


def test_ties_count_as_their_average():
    scores = keyword_scores(ITEMS, "# Small\n- small model")
    assert judge("keywords", scores, LABELS, ITEMS, per_source=10).strict == pytest.approx(0.5)


def test_entries_without_a_score_are_never_picked():
    text = compare(
        ITEMS,
        LABELS,
        interests_text="# T\n- small model",
        weights={"t": 1},
        per_source=10,
        ask=lambda each: None if each.url.endswith("/0") else {"t": 9 if LABELS[each.url] == 2 else 0},
    )
    assert "20 labelled entries: 5 of grade 2, 5 of grade 1, 10 of grade 0." in text
    assert "| blind | 0.25 |  | 0.50 |" in text
    assert "Without a score from the model: 1 entries." in text


def test_a_link_from_two_sources_is_one_entry():
    asked = []

    def ask(each):
        asked.append(each.url)
        return {"t": 5}

    twice = [*ITEMS, item(3, "Small model", source="hn")]
    text = compare(twice, LABELS, interests_text="# T\n- x", weights={"t": 1}, per_source=3, ask=ask)
    assert len(asked) == 20
    assert "Without a score from the model: 0 entries." in text


def test_labels_are_checked(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text('[{"url": "https://e.example/1", "grade": 3}]')
    with pytest.raises(ValueError, match="not a label"):
        read_labels(path)


def test_the_command_goes_on_where_it_was_cut_off(tmp_path, capsys):
    store = Store(str(tmp_path / "db"))
    for number in range(3):
        store.add(item(number, f"Small model {number}"))
    store.close()
    (tmp_path / "labels.json").write_text(json.dumps([{"url": item(n).url, "grade": n} for n in range(3)]))
    (tmp_path / "interests.md").write_text("# T\n- small model")
    (tmp_path / "config.json").write_text(
        '{"sources": [{"name": "p", "type": "hn", "query": "q"}], "topics": ["t"], "weights": {"t": 1}}'
    )
    options = ["compare"]
    for name, file in (
        ("config", "config.json"),
        ("db", "db"),
        ("labels", "labels.json"),
        ("interests", "interests.md"),
    ):
        options += [f"--{name}", str(tmp_path / file)]
    asked = []

    def model(prompt):
        asked.append(prompt)
        if len(asked) == 2:
            raise ConnectionResetError
        return '{"scores": {"t": 5}, "summary": "s", "reason": ""}'

    with pytest.raises(ConnectionResetError):
        main(options, model=model)
    assert main(options, model=model) == 0
    assert len(asked) == 4  # one kept, one lost, two asked the second time
    assert "3 labelled entries" in capsys.readouterr().out
