# Changelog

## Unreleased
- A whole day can be run from a config file: collect, remove duplicates, score, rank, write the digest.
- Interests file, archive search, stories across days, page-change watching, Telegram messages and votes, ranking evaluation.
- Project moved to the standard layout: `src/`, one `./check`, CI, architecture at four levels.
- The day file holds title, source, summary, reason and score of each entry, so other programs can show them.
- Scoring one item takes about 8 seconds instead of 35 (low thinking effort, same scores in a test).
- An entry shown in the last 60 days is never shown again, so a window of several days is safe.
- The model is told the length limits its answers are checked against. Refused answers fell from 28 % to none in a sample of 30.
