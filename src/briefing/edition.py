"""Make the spoken edition of a day that is already written: spoken.txt, then spoken.wav, in the day's folder.

It runs after the digest is on the disk, so nothing here can hold the digest back. Each file is written whole and is
its own mark: a run that was cut off goes on with the part that is missing.
"""

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from briefing.models import Item
from briefing.outbox import add_file
from briefing.replies import ask_once
from briefing.spoken import check_wording, script_line, write_script
from briefing.store import Store
from briefing.voice import VoiceError, speak

SCRIPT, SOUND = "spoken.txt", "spoken.wav"


@dataclass
class Edition:
    """What was done, one line each, and what went wrong."""

    done: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def make_edition(
    folder: Path, day: date, store: Store, model: Callable[[str], str], command: Sequence[str]
) -> Edition:
    """Write what is missing. A voice that fails is a problem, never an exception."""
    edition = Edition()
    script_path, sound_path = folder / SCRIPT, folder / SOUND
    if not script_path.exists():
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        script = write_script(day, meta, store.find, _asker(store, model))
        add_file(script_path, script.text)
        edition.done.append(f"spoken script {script_line(script)}")
    if not sound_path.exists():
        try:
            seconds = speak(command, script_path.read_text(encoding="utf-8"), sound_path)
            edition.done.append(f"spoken {sound_path} ({seconds:.0f} seconds)")
        except VoiceError as error:
            edition.problems.append(f"speech: {error}")
    return edition


def _asker(store: Store, model: Callable[[str], str]) -> Callable[[Item, str], str | None]:
    def ask(item: Item, prompt: str) -> str | None:
        if item.id is None:
            return None  # an entry that is no longer stored: the digest's own words have to do
        try:
            return ask_once(store, item.id, prompt, model, lambda reply: check_wording(reply, item))
        except sqlite3.Error:
            raise  # the database failing is not the model failing
        except Exception:  # noqa: BLE001 - whatever is wrong with the model, the script goes on without it
            return None

    return ask
