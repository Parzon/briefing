# 0002. Keep a model's answers under its name and a hash of the whole question

Date: 2026-12-29

**Situation.** Scoring is the slow part of a run, and an entry stays in the window for seven days. Its score must be used again, but not after the topics, the wording of the prompt or the entry changed.

On this server the model behind the address can also change: on the day this was built it was another one for seven minutes, in the middle of an evaluation.

**Choice.** The key is the entry, the SHA-256 of the prompt as it is sent, and the name that the server gives for its model at that moment. The raw answer is stored and checked again each time it is used.

**Rejected.** A version number in the code: somebody has to remember to raise it, and forgetting it is silent. Storing the parsed scores: a stricter check would not reach old rows.

**Cost.** After a change of the model, everything in the window is asked again, about 130 questions. One small extra request per question for the name. Rows of old prompts and models stay in the file; they are small.
