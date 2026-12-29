"""Make what is spoken of a day that is already written: gists.json, then spoken.txt, then spoken.wav, in its folder.

It runs after the digest is on the disk, so nothing here can hold the digest back. Each file is written whole and is
its own mark: a run that was cut off goes on with the part that is missing.
"""

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

from briefing.gist import gist_prompt, judge_gist
from briefing.models import Item
from briefing.outbox import add_file
from briefing.replies import Model, ask_once
from briefing.spoken import script_line, write_script
from briefing.store import Store
from briefing.story import Ask, tell
from briefing.voice import VoiceError, speak

GISTS, SCRIPT, SOUND = "gists.json", "spoken.txt", "spoken.wav"
"""A few words on each entry by its url, for the agent; the script; the script as sound."""


@dataclass
class Edition:
    """What was done, one line each, and what went wrong."""

    done: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def make_edition(folder: Path, day: date, store: Store, model: Model, command: Sequence[str]) -> Edition:
    """Write what is missing. A voice that fails is a problem, never an exception."""
    edition = Edition()
    script_path, sound_path = folder / SCRIPT, folder / SOUND
    ask = _asker(store, model)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    if not (folder / GISTS).exists() and (gists := _gists(meta, store, ask)):
        add_file(folder / GISTS, json.dumps(gists, indent=2, ensure_ascii=False) + "\n")
        edition.done.append(f"a few words on {len(gists)} of {len(meta['items'])} entries")
    if not script_path.exists():
        script = write_script(day, meta, store.find, ask)
        add_file(script_path, script.text)
        edition.done.append(f"spoken script {script_line(script)}")
    if not sound_path.exists():
        try:
            seconds = speak(command, script_path.read_text(encoding="utf-8"), sound_path)
            edition.done.append(f"spoken {sound_path} ({seconds:.0f} seconds)")
        except VoiceError as error:
            edition.problems.append(f"speech: {error}")
    return edition


def _gists(meta: dict[str, Any], store: Store, ask: Ask) -> dict[str, str]:
    """The words by the url of the entry. Entries whose words were refused every time are absent."""
    gists = {}
    for shown in meta["items"]:
        item = store.find(shown["source"], shown["url"])
        if item is None:
            continue
        words = tell(item, gist_prompt(item), partial(judge_gist, item=item), ask)
        if words is not None:
            gists[item.url] = words
    return gists


def _asker(store: Store, model: Model) -> Ask:
    def ask(item: Item, prompt: str, check: Callable[[str], str | None]) -> str | None:
        if item.id is None:
            return None  # an entry that is no longer stored: the digest's own words have to do
        try:
            return ask_once(store, item.id, prompt, model, check)
        except sqlite3.Error:
            raise  # the database failing is not the model failing
        except Exception:  # noqa: BLE001 - whatever is wrong with the model, the script goes on without it
            return None

    return ask
