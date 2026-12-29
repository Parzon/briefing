# Architecture

Four zoom levels (the C4 model). Stop reading when you know enough.

## Level 1: Context
Every morning one person gets a short, ranked list of papers, posts and releases, with a line saying why each matters.

```mermaid
flowchart LR
  owner([Owner])
  briefing[The Briefing]
  sources[(arXiv, Hacker News, feeds)]
  model[Local language model]
  channel[Email, later Telegram]
  deck[Flight Deck panel]

  sources -->|new items| briefing
  briefing -->|one item at a time| model
  briefing -->|digest| channel --> owner
  owner -->|thumbs up or down| briefing
  briefing -->|today's items| deck
```

## Level 2: Containers

```mermaid
flowchart LR
  timer["systemd timer, once a day"] --> program["briefing run (Python, standard library)"]
  config[("config JSON and interests.md")] --> program
  program <--> database[("SQLite file: items, votes, stories")]
  program -->|"HTTP, localhost:9931"| model["llama.cpp server"]
  program --> outbox[("outbox/DATE/: digest as text and HTML")]
```

| Container | Technology | Runs as | Lost if it dies |
|---|---|---|---|
| `briefing run` | Python 3.12, standard library only | Once a day, then exits | Nothing: running again for the same day continues or does nothing |
| Database | SQLite | A file | History, votes and stories |
| Outbox | One folder per day | Files | That day's digest, which can be made again |

**Built and tested offline; not yet connected:** sending the email or Telegram message, and the daily timer.

## Level 3: Components
Arrows point to what a module needs. `models` needs nothing.

```mermaid
flowchart TB
  main["__main__"] --> runner
  main --> agent --> wishes & shown & spoken & store
  main --> edition --> spoken & voice & store & outbox
  spoken --> facts & reader
  main --> config & web & lock & compare & scorecard
  compare --> evaluate & interests & rank
  runner --> sources --> collect --> arxiv & hn & rss
  runner --> dedupe & shown & reader & replies & rank & store & reading_list & health & outbox
  outbox --> email_render
  sources --> ratelimit & store
  pipeline --> rank & reader
  stories --> cluster
  store --> schema
  votes --> store
  telegram_render & email_render --> text
```

| Module | One job | Pure? |
|---|---|---|
| `models` | The `Item` record | yes |
| `arxiv`, `hn`, `rss` | Turn one source's answer into items | yes |
| `ratelimit` | Keep the agreed pause between requests, also between two processes | takes a clock and the store |
| `collect` | Fetch from one source, store what is new | takes a fetcher |
| `sources` | Ask every source, each once a day, and keep what became of it | takes fetchers |
| `replies` | Ask the model each question once | takes the model and the store |
| `dedupe` | Join the same thing seen in two places | yes |
| `cluster`, `stories` | Near-identical titles; stories that run over days | yes; `stories` writes through `store` |
| `store` | The only module that reads and writes the database | writes SQLite |
| `schema` | The shape of the database, upgraded in numbered steps | writes SQLite, called by `store` only |
| `reader` | Ask the model about one item and check its answer strictly | yes |
| `interests`, `rank`, `pipeline` | Score against the owner's interests, order, cap per source | yes |
| `feedback`, `votes` | Turn thumbs into topic weights; read Telegram's updates | yes |
| `evaluate` | Is one ranking better than another? | yes |
| `compare` | The model's order against plain keywords, on labelled entries | yes |
| `scorecard` | The share of shown entries that the owner wanted, by week | reads the outbox |
| `shown` | What earlier digests already showed, read from the outbox | reads files |
| `reading_list` | What the owner sent from the phone, checked line by line | reads a file |
| `health` | Has a source gone quiet, judged by its announcement days? | yes |
| `spoken` | The digest as a script for the ear; what may be spoken | takes the model |
| `facts` | Numbers and names of a wording that its source does not have | yes |
| `edition` | Make the spoken edition of a finished day, the missing parts only | writes files |
| `voice` | Run the voice program and check its sound file | runs a program |
| `outbox` | Write a finished day, whole or not at all | writes files |
| `search`, `weekly` | Search the archive; the weekly report | yes |
| `changes` | What changed on a watched page | yes |
| `text` | Untrusted text as one tidy, bounded line; links that may be followed | yes |
| `email_render`, `telegram_render` | Digest as email or Telegram messages, with outside text escaped | yes |
| `config` | Read the config file and name every problem in it | reads a file |
| `lock` | One run at a time | a file lock |
| `web` | The only module that opens a connection: sources and the model | no |
| `agent` | Answer the orchestrator's questions about the digests, and vote | reads the outbox, votes through `store` |
| `wishes` | What the spoken words ask for, by plain rules | yes |
| `runner` | One day from config to outbox | takes fetchers, model, clock |
| `__main__` | Command line | no |

## Level 4: Code
**One item through the model.** Text from the web is untrusted. `reader.build_prompt` puts it in as data, the model has no tools, and `reader.parse_reply` accepts only the exact expected shape. A bad answer means the item is listed without a score, never dropped and never trusted.

**Running twice.** The day's outbox folder is written under a temporary name and renamed when complete. If it exists, the run stops before fetching anything, unless forced.

## Across all levels
- **State** lives in the database; only `store` writes it.
- **What comes in** is checked in `arxiv`, `hn`, `rss` (sources), `reader` (model), `votes` (Telegram) and `runner` (config).
- **Power cut:** items already stored stay; the day's digest is either complete or absent.
