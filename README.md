# Briefing

A private daily radar. It collects papers, posts and releases, removes duplicates, lets a local model score them against your interests, and prepares a short digest.

**Status:** the whole path from sources to a finished digest works and is tested offline. Sending it and running it every morning come next.

## Run it

```bash
./check                                   # style, types and all tests; needs uv
uv run python -m briefing --help
uv run python -m briefing run --help      # one day, from a config file to an outbox folder
```

## How it is built

[docs/architecture.md](docs/architecture.md) shows it at four zoom levels.

Most of the code was written by a language model running on one graphics card (Muse Glimmer 1.5 30B). A larger model wrote the contracts and tests; the small one implemented them, one task at a time, in a sandbox, and only work that passed hidden tests was kept. Each such commit says so in its `Task:` line.

## Limits

- Nothing is sent yet: the digest is written to a folder.
- One user, one machine, English only.
- Scores are only as good as your interests file. Whether the model ranks better than plain keywords has not been measured yet; `evaluate` exists for that.

## Licence

MIT
