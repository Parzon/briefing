# Does the model pick better items than keywords? Protocol

Written on 2026-12-29 before any entry was read for labelling and before any score was looked at.

- **Pool:** every entry the digest of 29 December 2026 had to choose from: the running database of that morning, a
  window of 7 days, duplicates joined. All of them are labelled, not a sample.
- **Labels:** by one labeller (Claude, not the owner), from title and summary only, in shuffled order, with source,
  points and scores hidden. The measure is the topics and weights of the live config.
  - 2: on a topic of weight 2 or 3, or strongly on one of weight 1, and with something to learn or use: this belongs in the ten
  - 1: touches a topic, but is thin, narrow or mostly about something else
  - 0: not on any topic, or nothing in it
- **Rankings:**
  - *model*: as the live program orders them, `rank.combined_score` over the reader's scores, points bonus included
  - *keywords*: `interests.score` with `interests.md` in this folder, no points
- **Main number:** precision among the first ten, where only grade 2 counts as right, without the limit per source.
  Ties count as the average over all orders.
- **Also reported:** the same with grade 1 and 2 as right; with the live limit of 4 per source; nDCG at 10; the model
  without the points bonus; the share of grade 2 in the pool, which is what picking at random gives.
- **Entries whose model answer is refused** stay in the pool with no score, as in the live digest.

**Known leak.** One entry of the pool, "Memory in the Last Place", is the example in the README, printed there with its
model score. The labeller had read it. It is the only score that was seen before the labels were committed.
