"""Group near-duplicate titles. This runs over the whole archive, so it must stay fast."""

import math
import re

_TOKEN_RE = re.compile(r"[^\W_]+")


def tokens(title: str) -> frozenset:
    """The set of lower-cased runs of letters and digits in the title.
    tokens("Tool-Calling: A  Study (v2)!") == frozenset({"tool", "calling", "a", "study", "v2"})"""
    return frozenset(_TOKEN_RE.findall(title.lower()))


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
    if not titles:
        return []
    if math.isnan(threshold):
        return []
    if threshold > 1.0:
        return []

    token_sets = [tokens(t) for t in titles]

    if threshold <= 0.0:
        nonempty = [i for i, s in enumerate(token_sets) if s]
        return [nonempty] if len(nonempty) >= 2 else []

    n = len(titles)

    # Global token order: rarest first. Prefix filtering below relies on a
    # single order shared by every title.
    df: dict[str, int] = {}
    for s in token_sets:
        for tok in s:
            df[tok] = df.get(tok, 0) + 1
    rank = {
        tok: r
        for r, tok in enumerate(sorted(df, key=lambda tok: (df[tok], tok)))
    }

    parent = list(range(n))
    comp_size = [1] * n

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra = find(a)
        rb = find(b)
        if ra == rb:
            return
        if comp_size[ra] < comp_size[rb]:
            ra, rb = rb, ra
        parent[rb] = ra
        comp_size[ra] += comp_size[rb]

    # Inverted index over prefixes only. If two sets have Jaccard >= threshold
    # their prefixes (first len - ceil(threshold*len) + 1 tokens in global
    # order) must share a token, so probing only prefixes misses no link.
    index: dict[str, list[int]] = {}
    seen: dict[frozenset, int] = {}

    for i, s in enumerate(token_sets):
        if not s:
            continue
        first = seen.get(s)
        if first is not None:
            # Identical token set: Jaccard 1 with `first`, and every link
            # `first` could make this title could make too.
            union(i, first)
            continue
        seen[s] = i

        ordered = sorted(s, key=rank.__getitem__)
        prefix_len = len(s) - math.ceil(threshold * len(s) - 1e-9) + 1
        if prefix_len < 1:
            prefix_len = 1
        elif prefix_len > len(s):
            prefix_len = len(s)
        prefix = ordered[:prefix_len]

        candidates: set[int] = set()
        for tok in prefix:
            posting = index.get(tok)
            if posting:
                candidates.update(posting)

        la = len(s)
        for j in candidates:
            other = token_sets[j]
            lb = len(other)
            # Jaccard <= min/max; skip when even that bound is too low.
            if (la if la < lb else lb) / (lb if la < lb else la) < threshold:
                continue
            inter = len(s & other)
            if inter / (la + lb - inter) >= threshold:
                union(i, j)

        for tok in prefix:
            posting = index.get(tok)
            if posting is None:
                index[tok] = [i]
            else:
                posting.append(i)

    groups: dict[int, list[int]] = {}
    for i, s in enumerate(token_sets):
        if not s:
            continue
        root = find(i)
        group = groups.get(root)
        if group is None:
            groups[root] = [i]
        else:
            group.append(i)

    clusters = [g for g in groups.values() if len(g) >= 2]
    clusters.sort(key=lambda g: g[0])
    return clusters
