"""Group near-duplicate titles. This runs over the whole archive, so it must stay fast."""

import math
import re

_TOKEN_RE = re.compile(r"[^\W_]+")


def tokens(title: str) -> frozenset[str]:
    """The set of lower-cased runs of letters and digits in the title.
    tokens("Tool-Calling: A  Study (v2)!") == frozenset({"tool", "calling", "a", "study", "v2"})"""
    return frozenset(_TOKEN_RE.findall(title.lower()))


def _token_ranks(token_sets: list[frozenset[str]]) -> dict[str, int]:
    document_frequency: dict[str, int] = {}
    for token_set in token_sets:
        for token in token_set:
            document_frequency[token] = document_frequency.get(token, 0) + 1
    return {
        token: rank
        for rank, token in enumerate(
            sorted(document_frequency, key=lambda token: (document_frequency[token], token))
        )
    }


def _prefix_length(size: int, threshold: float) -> int:
    length = size - math.ceil(threshold * size - 1e-9) + 1
    return max(1, min(length, size))


def _prefix_tokens(token_set: frozenset[str], rank: dict[str, int], threshold: float) -> list[str]:
    ordered = sorted(token_set, key=rank.__getitem__)
    return ordered[: _prefix_length(len(token_set), threshold)]


def _candidate_indexes(index: dict[str, list[int]], prefix: list[str]) -> set[int]:
    candidates: set[int] = set()
    for token in prefix:
        candidates.update(index.get(token, ()))
    return candidates


def _jaccard_at_least(first: frozenset[str], second: frozenset[str], threshold: float) -> bool:
    first_size = len(first)
    second_size = len(second)
    smaller = first_size if first_size < second_size else second_size
    larger = second_size if first_size < second_size else first_size
    if smaller / larger < threshold:
        return False
    intersection = len(first & second)
    return intersection / (first_size + second_size - intersection) >= threshold


def _add_to_index(index: dict[str, list[int]], prefix: list[str], position: int) -> None:
    for token in prefix:
        posting = index.get(token)
        if posting is None:
            index[token] = [position]
        else:
            posting.append(position)


class _UnionFind:
    """Disjoint sets over positions, merged by attaching the smaller set to the larger."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._size = [1] * size

    def find(self, position: int) -> int:
        while self._parent[position] != position:
            self._parent[position] = self._parent[self._parent[position]]
            position = self._parent[position]
        return position

    def union(self, first: int, second: int) -> None:
        first_root = self.find(first)
        second_root = self.find(second)
        if first_root == second_root:
            return
        if self._size[first_root] < self._size[second_root]:
            first_root, second_root = second_root, first_root
        self._parent[second_root] = first_root
        self._size[first_root] += self._size[second_root]


def _link_title(
    position: int,
    token_set: frozenset[str],
    token_sets: list[frozenset[str]],
    rank: dict[str, int],
    threshold: float,
    index: dict[str, list[int]],
    union_find: _UnionFind,
) -> None:
    prefix = _prefix_tokens(token_set, rank, threshold)
    for candidate in _candidate_indexes(index, prefix):
        if _jaccard_at_least(token_set, token_sets[candidate], threshold):
            union_find.union(position, candidate)
    _add_to_index(index, prefix, position)


def _link_titles(token_sets: list[frozenset[str]], rank: dict[str, int], threshold: float) -> _UnionFind:
    union_find = _UnionFind(len(token_sets))
    index: dict[str, list[int]] = {}
    seen: dict[frozenset[str], int] = {}
    for position, token_set in enumerate(token_sets):
        if not token_set:
            continue
        first_position = seen.get(token_set)
        if first_position is not None:
            # Identical token set: Jaccard 1 with `first_position`, and every link
            # `first_position` could make this title could make too.
            union_find.union(position, first_position)
            continue
        seen[token_set] = position
        _link_title(position, token_set, token_sets, rank, threshold, index, union_find)
    return union_find


def _collect_clusters(token_sets: list[frozenset[str]], union_find: _UnionFind) -> list[list[int]]:
    groups: dict[int, list[int]] = {}
    for position, token_set in enumerate(token_sets):
        if not token_set:
            continue
        groups.setdefault(union_find.find(position), []).append(position)
    clusters = [group for group in groups.values() if len(group) >= 2]
    clusters.sort(key=lambda group: group[0])
    return clusters


def cluster_titles(titles: list[str], threshold: float = 0.8) -> list[list[int]]:
    """Group titles that are near-duplicates of each other.

    Two titles are linked when the Jaccard similarity of their token sets,
    len(A & B) / len(A | B), is at least `threshold`. Titles with no tokens are never linked.
    Clusters are the connected groups of linked titles (if a links to b and b links to c, all
    three are one cluster even when a and c are not similar enough themselves).

    Returns the clusters that have at least two titles, each as a sorted list of indexes into
    `titles`, and the clusters sorted by their first index.

    It must handle 12,000 titles of about a dozen words in a few seconds on one core. Comparing
    every title with every other title is too slow: index the tokens so that only titles
    sharing a token are compared.
    """
    if not titles or math.isnan(threshold) or threshold > 1.0:
        return []
    token_sets = [tokens(title) for title in titles]
    if threshold <= 0.0:
        nonempty = [position for position, token_set in enumerate(token_sets) if token_set]
        return [nonempty] if len(nonempty) >= 2 else []
    rank = _token_ranks(token_sets)
    union_find = _link_titles(token_sets, rank, threshold)
    return _collect_clusters(token_sets, union_find)
