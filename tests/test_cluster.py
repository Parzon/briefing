import random
import time

from briefing.cluster import cluster_titles, tokens


def test_tokens():
    assert tokens("Tool-Calling: A  Study (v2)!") == frozenset({"tool", "calling", "a", "study", "v2"})
    assert tokens("") == frozenset()


def test_small_example():
    titles = [
        "Small models learn tool calling from strict rules",       # 0
        "A survey of retrieval for code agents",                    # 1
        "Small models learn tool calling from strict rules!",      # 2  same tokens as 0
        "Small models learn tool calling from very strict rules",  # 3  8 of 9 tokens shared with 0 -> 0.889
        "A survey of retrieval for coding agents",                  # 4  6 of 8 shared with 1 -> 0.75, below 0.8
        "",                                                         # 5  empty: never clustered
        "",                                                         # 6
    ]
    assert cluster_titles(titles) == [[0, 2, 3]]
    assert cluster_titles(titles, threshold=0.7) == [[0, 2, 3], [1, 4]]


def test_clusters_join_through_a_chain():
    # a~b and b~c but a and c are below the threshold: still one cluster (single link)
    a = "one two three four five six seven eight nine ten"
    b = "one two three four five six seven eight nine eleven"     # 9/11 with a = 0.818
    c = "one two three four five six seven eight twelve eleven"   # 9/11 with b, 8/12 with a = 0.667
    assert cluster_titles([a, c, "unrelated words here", b]) == [[0, 1, 3]]


def test_no_clusters():
    assert cluster_titles(["alpha beta", "gamma delta", "epsilon"]) == []
    assert cluster_titles([]) == []


def make_titles(n, seed):
    rnd = random.Random(seed)
    vocab = [f"w{i}" for i in range(6000)]
    titles, expected = [], []
    while len(titles) < n:
        base = rnd.sample(vocab, 12)
        start = len(titles)
        titles.append(" ".join(base))
        copies = rnd.choice([0, 0, 0, 1, 2])
        for _ in range(copies):
            variant = list(base)
            variant[rnd.randrange(12)] = "x" + str(rnd.randrange(10 ** 9))   # 11 of 13 tokens shared = 0.846
            rnd.shuffle(variant)
            titles.append(" ".join(variant))
        if copies:
            expected.append(list(range(start, start + copies + 1)))
    return titles, expected


def test_twelve_thousand_titles_in_under_four_seconds():
    titles, expected = make_titles(12000, seed=7)
    t0 = time.perf_counter()
    got = cluster_titles(titles)
    elapsed = time.perf_counter() - t0
    assert got == expected
    assert elapsed < 4.0, f"too slow: {elapsed:.1f} s (comparing every pair of titles will not pass)"
