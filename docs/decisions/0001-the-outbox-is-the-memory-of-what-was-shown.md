# 0001. The outbox is the memory of what was shown

Date: 2026-12-29

**Situation.** Entries of the reading list must appear in one digest each, also when the power fails at any moment. A table "shown" in the database would have to change together with the day's folder, and no transaction covers both. Marked too early, an entry is lost; marked too late, it is shown twice.

**Choice.** What was shown is read back from the `meta.json` files of the finished days. The rename that makes a digest visible is also what marks its entries as shown, in one step.

**Rejected.** A table with repair at the next start: more code, and a second record that can disagree with the digests.

**Cost.** The day folders must stay. Deleting old ones brings their reading list entries back, unless the bridge's file is trimmed as well. Every run reads one small file per past day: a few hundred a year.
