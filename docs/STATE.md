# State, 29 December 2026 (remove before the last merge)

- Branch feat/papers stands on feat/phase-2; neither is merged. Everything named in CHANGELOG.md works and is tested.
- Running, one after the other, resumable, in `~/local-ai/private/briefing-eval/`: unit `briefing-eval` (job.sh: scores of the 134 labelled entries, then 20 spoken wordings), then unit `briefing-pick` (after.sh: the picks of the week, into pick.log and picks.json).
- Next: `python3 explore.py` there; results into docs/evaluation and README; one whole run with the real model on a copy; merge both without a push.
