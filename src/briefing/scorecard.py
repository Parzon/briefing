"""How good were the picks of a week? The share of shown entries that the owner wanted, from the votes.

A thumb up or the mark "worth a paper" says that an entry was wanted, a thumb down that it was not. The week of an entry
is the week of the digest that showed it, whenever the vote came.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

VoteCounts = Mapping[str, int]
"""{"up": int, "down": int, "paper": int}, each user counted once, as `Store.vote_counts` gives them."""


@dataclass(frozen=True)
class ShownEntry:
    """One entry of a digest, as meta.json has it."""

    source: str
    url: str


@dataclass(frozen=True)
class Tally:
    """The entries shown, and what the votes said about them."""

    shown: int = 0
    wanted: int = 0
    unwanted: int = 0

    @property
    def voted(self) -> int:
        return self.wanted + self.unwanted

    @property
    def precision(self) -> float | None:
        """The share of wanted entries among those with a vote; None without votes. An entry without a vote is not
        counted as wrong, because not voting mostly means not having the time."""
        return self.wanted / self.voted if self.voted else None

    def plus(self, counts: VoteCounts) -> "Tally":
        """This tally with one more shown entry. As many votes for as against say nothing, like no vote."""
        balance = counts.get("up", 0) + counts.get("paper", 0) - counts.get("down", 0)
        return Tally(self.shown + 1, self.wanted + int(balance > 0), self.unwanted + int(balance < 0))


@dataclass(frozen=True)
class Scorecard:
    """One week. `days` counts its finished digests."""

    monday: date
    days: int
    total: Tally
    by_source: dict[str, Tally]


def shown_in_week(outbox: Path, monday: date) -> tuple[int, list[ShownEntry]]:
    """The number of finished digests from `monday` to Sunday, and the entries they showed. Own reading list entries are
    not picks of the program and are left out."""
    days = 0
    entries: list[ShownEntry] = []
    for number in range(7):
        try:
            text = (outbox / (monday + timedelta(days=number)).isoformat() / "meta.json").read_text(
                encoding="utf-8"
            )
            items = json.loads(text)["items"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        days += 1
        entries.extend(
            ShownEntry(item["source"], item["url"])
            for item in items
            if isinstance(item, dict) and {"source", "url"} <= item.keys()
        )
    return days, entries


def score_week(
    monday: date, days: int, shown: list[ShownEntry], votes: Mapping[tuple[str, str], VoteCounts]
) -> Scorecard:
    """Count the votes of a week. `votes` has the counts of an entry under (source, url)."""
    total = Tally()
    by_source: dict[str, Tally] = {}
    for entry in shown:
        counts = votes.get((entry.source, entry.url), {})
        total = total.plus(counts)
        by_source[entry.source] = by_source.get(entry.source, Tally()).plus(counts)
    return Scorecard(monday, days, total, dict(sorted(by_source.items())))


def render(card: Scorecard) -> str:
    """The scorecard as plain text:

    Week of 2026-12-28: 2 digests, 20 entries shown, 9 with a vote
    Precision: 0.67 (6 wanted, 3 not)
    arxiv: 0.75 (3 wanted, 1 not, 8 shown)
    hn: no votes (12 shown)
    """
    total = card.total
    lines = [
        f"Week of {card.monday.isoformat()}: {card.days} digests, {total.shown} entries shown, {total.voted} with a vote"
    ]
    if total.precision is None:
        lines.append("Precision: unknown, there are no votes yet")
    else:
        lines.append(f"Precision: {total.precision:.2f} ({total.wanted} wanted, {total.unwanted} not)")
    for source, tally in card.by_source.items():
        if tally.precision is None:
            lines.append(f"{source}: no votes ({tally.shown} shown)")
        else:
            lines.append(
                f"{source}: {tally.precision:.2f} ({tally.wanted} wanted, {tally.unwanted} not, {tally.shown} shown)"
            )
    return "\n".join(lines) + "\n"
