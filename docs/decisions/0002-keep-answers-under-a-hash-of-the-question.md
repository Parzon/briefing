# 0002. Keep the model's answers under a hash of the whole question

Date: 2026-12-29

**Situation.** Scoring is the slow part of a run, and an entry stays in the window for seven days. Its score must be used again, but not after the topics, the wording of the prompt or the entry changed.

**Choice.** The key is the entry and the SHA-256 of the prompt as it is sent. The raw answer is stored and checked again each time it is used.

**Rejected.** A version number in the code: somebody has to remember to raise it, and forgetting it is silent. Storing the parsed scores: a stricter check would not reach old rows.

**Cost.** Another model behind the same address does not change the key. After changing the model, old scores stay until their entries leave the window, or until the table `replies` is emptied. Rows of old prompts stay in the file; they are small.
