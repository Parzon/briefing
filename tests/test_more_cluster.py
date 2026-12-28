import random
import time

from briefing.cluster import cluster_titles, tokens


def test_tokens_other():
    assert tokens("GPT-5 vs. Llama 3: who wins?") == frozenset(
        {"gpt", "5", "vs", "llama", "3", "who", "wins"}
    )


def test_threshold_is_inclusive_and_order_is_by_first_index():
    t = ["a b c d", "a b c d e", "x y", "z", "y x", "a b c d f"]
    # 0-1: 4/5 = 0.8 (inclusive); 0-5: 4/5; 1-5: 4/6; 2-4 identical
    assert cluster_titles(t) == [[0, 1, 5], [2, 4]]
    assert cluster_titles(t, threshold=0.81) == [[2, 4]]


def test_repeated_words_do_not_change_similarity():
    assert cluster_titles(["go go go rust", "rust go", "python"]) == [[0, 1]]


def make(n, seed, size):
    rnd = random.Random(seed)
    vocab = [f"t{i}" for i in range(8000)]
    titles, expected = [], []
    while len(titles) < n:
        base = rnd.sample(vocab, size)
        start = len(titles)
        titles.append(" ".join(base))
        if rnd.random() < 0.3:
            v = list(base)
            v[0] = "u" + str(rnd.randrange(10**9))
            titles.append(" ".join(reversed(v)))
            expected.append([start, start + 1])
    return titles, expected


def test_fifteen_thousand_titles_fast():
    titles, expected = make(15000, seed=11, size=15)  # 14 of 16 shared = 0.875
    t0 = time.perf_counter()
    got = cluster_titles(titles)
    assert got == expected
    assert time.perf_counter() - t0 < 6.0
