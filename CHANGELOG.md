# Changelog

## Unreleased
- `briefing agent` simply tells the news: for briefing, digest, "digestive", updates, headlines and whatever fits no other rule. When the wanted day or week is not there, the nearest news is told at once. The help text comes only when somebody asks for it.
- The news of the week include today; what you missed does not. "Monday's news", "the top story" and "tell me more" are understood.
- All titles of a day fit into two sentences, which is what a voice says.
- `briefing agent` gives the whole stored text of an entry with it, as `"material"`, so that a voice can answer questions about it without inventing. It says plainly when only the title is known.
- An entry is also found by its name, as it was heard ("numeric bridge", "Murtiku Bench").
- The text that people write with a Hacker News post is stored, also for posts that were stored without it.
- `briefing pick`: five papers of the week that suit a film or a post, with the reasons, and all fields as JSON.
- New sources: the daily papers of Hugging Face with their votes, and once a month the most cited papers of the year.
- arXiv is asked at most every ten seconds, and less often when it says that it gets too many requests.
- A limit on the questions to the model per run (`"scoring"` in the config); your keywords decide what goes first.
- What you saved on the phone comes first in the next digest, each entry once (`"reading_list"` in the config).
- A spoken edition of two to three minutes (`"speech"` in the config): three things are told as to a friend, the rest is named. Long sentences, print words, recited passages, and numbers or names that are not in the entry are refused.
- `briefing agent`: ask for the news by voice, for more about one entry, keep or reject it, or hear what you missed.
- `briefing scorecard`: how many picks of a week were wanted, from the votes.
- `briefing compare`: the model against plain keywords on labelled entries.
- The model is asked about an entry once, not every day. A run that was cut off goes on where it stopped.
- The digest says when a source has gone quiet, without false alarms on weekends and holidays, and when the model did not answer.
- An answer of a source that is larger than 10 MB or takes longer than two minutes is refused, for that source only.
- The pause between arXiv requests holds between processes and after a restart. Two runs at once are refused (exit code 5).
- Databases of earlier versions are upgraded when they are opened, in one transaction.
- A whole day can be run from a config file: collect, remove duplicates, score, rank, write the digest.
- Interests file, archive search, stories across days, page-change watching, Telegram messages and votes, ranking evaluation.
- Project moved to the standard layout: `src/`, one `./check`, CI, architecture at four levels.
- The day file holds title, source, summary, reason and score of each entry, so other programs can show them.
- Scoring one item takes about 8 seconds instead of 35 (low thinking effort, same scores in a test).
- An entry shown in the last 60 days is never shown again, so a window of several days is safe.
- The model is told the length limits its answers are checked against. Refused answers fell from 28 % to none in a sample of 30.
