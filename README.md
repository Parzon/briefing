# Briefing

A private daily radar. It collects papers, posts and releases, removes duplicates, lets a local model score them against your interests, and prepares a short digest.

**Status:** runs every morning on the author's server and shows up in [Flight Deck](https://github.com/Parzon/flight-deck). Sending it by email or Telegram comes next.

```
1. Memory in the Last Place: Stored Records for Coding Agents with a Bounded Net Loss (arxiv, score 5.5) [cs.AI, cs.CL]
   Study of a last-place memory rule for LLM coding agents using Qwen3.5-4B and Qwen2.5-1.5B on MBPP+ and HumanEvalFix,
   bounding net loss from faulty retrieved records via a prepaid budget and test-based acceptance.
   Why: Directly about coding agents, verification via tests, and small models [...]
   https://arxiv.org/abs/2612.41406
```

From the digest of 29 December 2026: 262 entries fetched, 134 new ones scored by a local model, ten shown.

## Run it

```bash
./check                                   # style, types and all tests; needs uv
uv run python -m briefing --help
uv run python -m briefing run --help      # one day, from a config file to an outbox folder
```

A config file looks like this. The scoring model is any OpenAI-style server on `127.0.0.1:9931`.

```json
{"sources": [{"name": "papers", "type": "arxiv", "categories": ["cs.CL", "cs.AI"], "max_results": 60},
             {"name": "agents", "type": "hn", "query": "coding agents"},
             {"name": "blogs", "type": "rss", "feeds": ["https://simonwillison.net/atom/everything/"]}],
 "topics": ["small and local language models", "coding agents and how to check their work"],
 "weights": {"small and local language models": 3, "coding agents and how to check their work": 3},
 "limits": {"items": 10, "per_source": 4, "days": 7}}
```

## How it is built

[docs/architecture.md](docs/architecture.md) shows it at four zoom levels.

Most of the code was written by a language model running on one graphics card (Muse Glimmer 1.5 30B). A larger model wrote the contracts and tests; the small one implemented them, one task at a time, in a sandbox, and only work that passed hidden tests was kept. Each such commit says so in its `Task:` line.

## Limits

- Nothing is sent yet: the digest is written to a folder.
- Every entry in the window is scored again each day, about 10 seconds each on a busy GPU. A score cache is planned.
- One user, one machine, English only.
- Scores are only as good as your interests file. Whether the model ranks better than plain keywords has not been measured yet; `evaluate` exists for that.

## Licence

MIT
