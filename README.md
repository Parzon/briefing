# Briefing

A private daily radar. It collects papers, posts and releases, lets a local model score them against your interests, and prepares a short digest: to read, to hear on a walk, or to ask about by voice.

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
uv run python -m briefing run --config config.json --db briefing.sqlite3 --outbox outbox --date "$(date +%F)"
```

A config file looks like this. The scoring model is any OpenAI-style server on `127.0.0.1:9931`.

```json
{"sources": [{"name": "papers", "type": "arxiv", "categories": ["cs.CL", "cs.AI"], "max_results": 60},
             {"name": "agents", "type": "hn", "query": "coding agents"},
             {"name": "blogs", "type": "rss", "feeds": ["https://simonwillison.net/atom/everything/"]}],
 "topics": ["small and local language models", "coding agents and how to check their work"],
 "weights": {"small and local language models": 3, "coding agents and how to check their work": 3},
 "limits": {"items": 10, "per_source": 4, "days": 7},
 "reading_list": "~/home-inbox/reading-list.jsonl",
 "speech": {"command": ["~/.local/bin/cpu-voice", "speak"]}}
```

The last two are optional. [docs/config.example.json](docs/config.example.json) shows every kind of source and setting.

- **Sources:** `arxiv` (categories), `hn` (a Hacker News search), `rss` (feeds), `hf` (the daily papers of Hugging Face, with votes) and `openalex` (the most cited papers of the year, once a month).
- **`"scoring": {"questions": 150, "interests": "~/interests.md"}`** limits how many new entries the model judges in one run. The keywords in that file decide which go first.
- **Reading list:** a file with one JSON object per line, `{"id", "added", "url", "text"}`, written by another program. Its entries come first in the next digest, each once.
- **Speech:** a program that is called with `--out FILE.wav` and gets the text on standard input, such as [cpu-voice](https://github.com/Parzon/cpu-voice). The day's folder then also has `spoken.txt` and `spoken.wav`. The digest is on the disk before the voice starts, so a voice that fails costs only the sound; running the day again tries it again.

A run that was cut off is started again with the same command and goes on where it stopped. Exit codes: 0 written, 1 every source failed, 2 the config is wrong, 3 written but something failed, 4 the day was already written, 5 another run is going. [docs/briefing-run.service](docs/briefing-run.service) runs it every morning and starts it again after a cut.

What it sounds like, from the spoken edition of 29 December 2026:

> The third is a paper called Looped Weight-Space Programming. A language model wrote the numbers inside a small looping network by hand. The network repeats one step as many times as a maze needs. Trained the usual way, it solves none of the hard mazes. Written by hand, it solves every one. It keeps working on much bigger mazes. If you build small models, a failure may be about training, not size.

### Other commands

| Command | What it does |
|---|---|
| `briefing agent --db DB --outbox DIR` | Answers one request in words, as JSON on standard input: "what is in the news", "more about the third one", "keep that one", "what did I miss this week". When one entry is meant, everything stored about it comes along as `material` for a model to answer from. [docs/agent.toml](docs/agent.toml) is the entry for a voice orchestrator |
| `briefing pick --db DB --date DAY [--json FILE] [--covered PATH]` | Five papers of the last seven days that suit a film or a post, scored by votes, code, licence, what they need to run and whether there is something to see. Needs a source of type `hf` |
| `briefing scorecard --db DB --outbox DIR --date DAY` | How many picks of that week were wanted, from the votes |
| `briefing compare --config C --db DB --labels L --interests I` | The model's order against plain keywords, on entries you labelled |

## How it is built

[docs/architecture.md](docs/architecture.md) shows it at four zoom levels.

The first version was mostly written by a language model running on one graphics card (Muse Glimmer 1.5 30B). A larger model wrote the contracts and tests; the small one implemented them, one task at a time, in a sandbox, and only work that passed hidden tests was kept. Each such commit says so in its `Task:` line. Later parts, such as the reading list, the spoken edition and `pick`, were written by the larger model (Claude).

## Does the model pick better than keywords?

Not with the default formula. Measured on one day, 134 labelled entries, one labeller:

| Order | Right among the first ten |
|---|---|
| the model, mean over the topics (default) | 0.30 |
| the model, best topic (`"scoring": {"order": "best topic"}`) | 0.52, but this formula was found on the same day's labels |
| plain keywords | 0.64 |
| blind | 0.19 |

Three entries decide between first and last, so this is a hint and no proof. [The whole result, with its doubts](docs/evaluation/result-2026-12-29.md).

## Limits

- Nothing is sent yet: the digest is written to a folder.
- One user, one machine, English only.
- A new entry costs one question to the model: about 16 seconds in a rehearsal with other work on the server, so 150 questions took about 40 minutes.
- The checks of the spoken edition see numbers, names, length and copied words. They do not see an exaggeration: "cheap enough to tolerate none" was once said of a post that says its tolerance went "way down".
- The limit on questions counts per run: a run that was cut off gets a new one when it starts again.
- Votes are counted, but the topic weights do not learn from them yet.
- The arXiv holidays are listed to the end of 2027.

## Licence

MIT for this code, which uses only the Python standard library. The programs it can talk to have their own: Muse Glimmer 1.5 30B (Apache 2.0) behind llama.cpp (MIT) for the scores, and cpu-voice (MIT, with the Kokoro voice under Apache 2.0) for the sound.
