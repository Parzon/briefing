"""Ask the model each question once: an accepted answer is kept with the entry and the exact question."""

import hashlib
from collections.abc import Callable
from typing import Protocol


class ReplyStore(Protocol):
    """Where answers are kept; `store.Store` in the program."""

    def reply(self, item_id: int, prompt_hash: str) -> str | None: ...

    def keep_reply(self, item_id: int, prompt_hash: str, reply: str) -> None: ...


def prompt_hash(prompt: str) -> str:
    """The key of a question. It covers the whole prompt: the entry's text, the topics and the wording around them.
    So there is no version number that somebody has to remember to raise."""
    return hashlib.sha256(prompt.encode("utf-8", "surrogatepass")).hexdigest()


def ask_once[Checked](
    store: ReplyStore,
    item_id: int,
    prompt: str,
    model: Callable[[str], str],
    check: Callable[[str], Checked | None],
) -> Checked | None:
    """The checked answer to `prompt`, from the store when it is there, otherwise from the model.

    `check` turns a raw answer into a value, or None when it is refused. Only accepted answers are kept, so a refused
    one is asked again next time. A kept answer goes through `check` too: when the rules became stricter, or the
    stored text was damaged, it is asked again. An exception of the model is passed on.
    """
    key = prompt_hash(prompt)
    kept = store.reply(item_id, key)
    if kept is not None:
        checked = check(kept)
        if checked is not None:
            return checked
    answer = model(prompt)
    checked = check(answer)
    if checked is not None:
        store.keep_reply(item_id, key, answer)
    return checked
