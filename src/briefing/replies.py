"""Ask a model each question once: an accepted answer is kept with the entry, the exact question and the model's name."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


class ReplyStore(Protocol):
    """Where answers are kept; `store.Store` in the program."""

    def reply(self, item_id: int, prompt_hash: str, model: str | None = None) -> str | None: ...

    def keep_reply(self, item_id: int, prompt_hash: str, model: str, reply: str) -> None: ...


@dataclass(frozen=True)
class Model:
    """A model that can be asked. `name` says which one answers at this moment: behind the same address it can change
    from one minute to the next, and scores of two models must not be mixed. It raises when nobody answers."""

    answer: Callable[[str], str]
    name: Callable[[], str]


def prompt_hash(prompt: str) -> str:
    """The key of a question. It covers the whole prompt: the entry's text, the topics and the wording around them.
    So there is no version number that somebody has to remember to raise."""
    return hashlib.sha256(prompt.encode("utf-8", "surrogatepass")).hexdigest()


def ask_once[Checked](
    store: ReplyStore,
    item_id: int,
    prompt: str,
    model: Model,
    check: Callable[[str], Checked | None],
) -> Checked | None:
    """The checked answer to `prompt`, from the store when this model gave it before, otherwise from the model.

    `check` turns a raw answer into a value, or None when it is refused. Only accepted answers are kept, so a refused
    one is asked again next time. A kept answer goes through `check` too: when the rules became stricter, or the
    stored text was damaged, it is asked again. When no model says its name, a kept answer of any model is used. An
    exception of `model.answer` is passed on.
    """
    key = prompt_hash(prompt)
    kept = store.reply(item_id, key, name_of(model))
    if kept is not None:
        checked = check(kept)
        if checked is not None:
            return checked
    answer = model.answer(prompt)
    checked = check(answer)
    name = name_of(model)
    if checked is not None and name is not None:
        store.keep_reply(item_id, key, name, answer)
    return checked


def name_of(model: Model) -> str | None:
    """The name of the model that answers now, or None when it cannot be found out."""
    try:
        return model.name()
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
