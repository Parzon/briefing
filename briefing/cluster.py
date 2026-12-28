"""Group near-duplicate titles. This runs over the whole archive, so it must stay fast."""


def tokens(title: str) -> frozenset:
    """The set of lower-cased runs of letters and digits in the title.
    tokens("Tool-Calling: A  Study (v2)!") == frozenset({"tool", "calling", "a", "study", "v2"})"""
    raise NotImplementedError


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
    raise NotImplementedError
