# State of feat/phase-2, 29 December 2026 (remove before the merge)

- Works, with tests: score cache per model, size limit, shared rate limit, once per day, source health, scorecard, reading list, spoken edition (heard for real with cpu-voice), `briefing agent`, `briefing compare`.
- Labels and protocol are committed; the keyword order is measured. The model's scores of the 134 labelled entries are being made: `~/local-ai/private/briefing-eval/`, unit `briefing-eval`, again after a cut with `systemd-run --user --unit=briefing-eval ~/local-ai/private/briefing-eval/job.sh`.
- Next: `python3 explore.py` there, then the numbers into `docs/evaluation/result-2026-12-29.md` and the README; one whole run with the real model on a copy.
