# Architecture

Four zoom levels (the C4 model). Stop reading when you know enough.

## Level 1: Context
Every morning one person gets a short, ranked list of papers, posts and releases, with a line saying why each matters. What they saved on the phone comes first, and the same list can be heard on a walk or asked for by voice.

```mermaid
flowchart LR
  owner([Owner])
  briefing[The Briefing]
  sources[(arXiv, Hacker News, feeds)]
  bridge[Apple Bridge]
  model[Local language model]
  voice[cpu-voice]
  deck[Flight Deck panel]
  orchestrator[Voice orchestrator]

  sources -->|new items| briefing
  owner -->|saves a link on the phone| bridge -->|reading list| briefing
  briefing -->|one item at a time| model
  briefing -->|a script| voice -->|sound| briefing
  briefing -->|today's items| deck --> owner
  owner -->|"what is in the news? keep that one"| orchestrator -->|one request| briefing
```

## Level 2: Containers

```mermaid
flowchart LR
  timer["systemd timer, once a day"] --> program["briefing run (Python, standard library)"]
  config[("config JSON")] --> program
  list[("reading list, JSON lines, written by the Apple Bridge")] --> program
  program <--> database[("SQLite file: items, votes, stories, kept answers of the model, marks")]
  program -->|"HTTP, localhost:9931"| model["llama.cpp server"]
  program -->|"text in, WAV out"| voice["cpu-voice speak"]
  program <--> outbox[("outbox/DATE/: digest as text and HTML, meta.json, gists.json, spoken.txt, spoken.wav")]
  orchestrator["orchestrator"] -->|"JSON on standard input"| agent["briefing agent"]
  outbox --> agent
  agent <-->|votes| database
```

| Container | Technology | Runs as | Lost if it dies |
|---|---|---|---|
| `briefing run` | Python 3.12, standard library only | Once a day, then exits. One at a time, by a file lock | Nothing: running again for the same day goes on where it stopped |
| `briefing agent` | the same program | Once per question, for a tenth of a second | Nothing |
| Database | SQLite, upgraded in place | A file | History, votes, stories; the model has to be asked again |
| Outbox | One folder per day | Files | Those digests, and the memory of what was already shown |

**Built and tested offline; not yet connected:** sending by email or Telegram, page watching, archive search, stories, and the learning of topic weights from votes.

## Level 3: Components
Arrows point to what a module needs. `models` needs nothing.

```mermaid
flowchart TB
  main["__main__"] --> runner
  main --> agent --> finding & telling & library
  finding --> library --> wishes & shown
  wishes --> places
  edition --> gist --> story
  telling --> library & material & ear & store
  main --> picking --> pick & paper_pages & replies & store
  main --> edition --> spoken & voice & store & outbox
  spoken --> story --> ear & facts & reader
  ear --> facts
  main --> config & web & lock & compare & scorecard
  compare --> evaluate & interests & rank
  runner --> sources --> collect --> arxiv & hn & rss & hf & openalex
  runner --> dedupe & shown & reader & replies & preselect & rank & store & reading_list & health & outbox
  outbox --> email_render
  sources --> ratelimit & store
  preselect & config --> interests
  pipeline --> rank & reader
  stories --> cluster
  store --> schema
  votes --> store
  telegram_render & email_render --> text
```

| Module | One job | Pure? |
|---|---|---|
| `models` | The records `Item`, `Collection` and `PaperFacts` | yes |
| `arxiv`, `hn`, `rss`, `hf`, `openalex` | Turn one source's answer into items, `hf` also into facts about papers | yes |
| `ratelimit` | Keep the agreed pause between requests, also between two processes | takes a clock and the store |
| `collect` | Fetch from one source, store what is new | takes a fetcher |
| `sources` | Ask every source, each once a day, and keep what became of it | takes fetchers |
| `preselect` | Which entries the model is asked about when there are too many | yes |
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
| `spoken` | The digest as a script for the ear: three told, the rest named | takes the model |
| `story` | Ask the model to tell one thing, check each part of the answer, send it back with the reasons | takes the model |
| `ear` | What can be followed when it is heard once | yes |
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
| `pick` | The score of a paper for a film or post, taken apart, and why | yes |
| `picking` | Gather the week's papers, look closer at the best, choose five | takes fetchers, the model and the store |
| `paper_pages` | Licence of a paper, README and licence of its code | takes fetchers |
| `agent` | One request of the orchestrator in, one answer out | reads the outbox, votes through `store` |
| `library` | The digests of the last days, for somebody who asks about them | reads the outbox |
| `finding` | Which entry is meant: by name as heard, by words, by what was said last | yes |
| `telling` | What the agent says: a day, a week, one entry, a vote | votes through `store` |
| `material` | The stored text of one entry with its source, for the orchestrator's model | yes |
| `places` | Which place in the list is meant, as a recogniser writes small numbers | yes |
| `gist` | A few spoken words on what an entry is, asked for and checked | takes the model |
| `wishes` | What the spoken words ask for, by plain rules | yes |
| `runner` | One day from config to outbox | takes fetchers, model, clock |
| `__main__` | Command line | no |

## Level 4: Code
**One item through the model.** Text from the web is untrusted. `reader.build_prompt` puts it in as data, the model has no tools, and `reader.parse_reply` accepts only the exact expected shape. An item whose answer is refused is not in the digest of that day, and is asked about again in the next run.

**Each stage once per day.** Every stage leaves its own mark, and a run that was cut off skips what is marked:

| Stage | Done once per | The mark |
|---|---|---|
| Collect | day and source | a row in `collections`, only when nothing of the source failed |
| Score, word for the ear | entry, exact question and model | a row in `replies`; the key has a hash of the whole prompt and the model's name, so other topics, another wording or another model ask again |
| Write the digest | day | the folder `outbox/DATE` with its `meta.json`, written as `DATE.tmp`, flushed, then renamed |
| Show a reading list entry | entry | its id in the `meta.json` of the digest that showed it |
| A few words on each entry, script, sound | day | `gists.json`, `spoken.txt`, `spoken.wav`, each renamed into place when whole |

`--force` collects and writes the day again. It does not ask the same model the same question again.

**Three told, the rest named.** The first three entries of the digest with enough text are told in 60 to 80 words, the others get one sentence of at most 15. The model answers in parts, so that code can look at each:

| Part | What code checks |
|---|---|
| what, surprising, why | `ear`: at most 20 words a sentence, nothing that only works in print. At most one number, and a round one. `facts`: no number or name that the entry does not have; rounding needs a word such as "about". No more than six words in a row from the source |
| evidence | copied letter by letter from the entry, with the number of the surprise in it |

A refused answer goes back with the reasons, three rounds at most (`story.tell`); then the next entry of the digest is told instead. The bridge between two stories needs one word that stands in both, other than "agents" or "models", and most days have none. Without a model, every entry is still named by code.

**Five papers out of three hundred.** `pick.score` gives up to 100 points: votes 10, stars 10, code 15, licence 20, runs here 25, something to see 20. Licence and README cost a slow request and a question to the model, so `picking.choose` always takes the paper that can still reach most (`pick.most_possible`) and learns one thing more about it. A paper without open questions on top is the next pick, because no other can pass it.

**One question through the agent.** `wishes` turns the spoken words into a wish by plain rules, and what fits none of them is a wish for the news, unless the words are plainly about something else, such as the lights: then the answer is `not_mine`, and the orchestrator asks somebody else. After the word "number", `places` takes the number that sounds nearest, because nearly every word there is one. An answer gives what there is: `telling` says the nearest news when the wanted day is missing, and never explains how to ask. `tests/spoken_requests.txt` and its sequel hold 141 ways of asking, and four more lists the misheard numbers and the questions for others. Each second list was written after the rules, and its first line says how many were right at first sight. An entry is found by its name first, as a recogniser may have written it, then by its number in the list that was read out last, then by what was spoken of last. Names that are only similar are good enough for an answer, never for a vote. With one entry comes `material`: title, source, link and the stored text word for word, at most 4,000 characters, or the plain statement that only the title is known. The orchestrator gives it to the model that talks, not to the one that chooses agents, because it is text from the web.

**The pause between arXiv requests.** `store.take_slot` gives out moments in a write transaction: the later of now and ten seconds after the last one. The caller sleeps until its moment. Two processes therefore get two different moments, and a restart finds the last one in the file.

**Is a source quiet or dead?** `health` counts back from today over the days with a run on which the source could have had news. For arXiv those are the mornings after an announcement: not the weekend, and not after the batch of a holiday.

## Across all levels
- **State** lives in the database, which only `store` and `schema` touch, and in the outbox, which only `outbox` writes. [Why both](decisions/0001-the-outbox-is-the-memory-of-what-was-shown.md).
- **What comes in** is checked in `arxiv`, `hn`, `rss` (sources), `web` (size and time), `reading_list` (the phone), `reader` and `spoken` (model), `votes` (Telegram), `agent` (orchestrator) and `config`.
- **What goes out** is escaped in `email_render`, `telegram_render` and `agent`.
- **Power cut:** what was collected and answered stays; the day's digest is either complete or absent.
- **Going back a version** is safe: upgrades of the database only add tables, which older releases ignore.
