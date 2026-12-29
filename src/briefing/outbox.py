"""Write a finished day into the outbox so that a power cut leaves the whole day or nothing."""

import json
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from briefing import email_render
from briefing.reading_list import ReadingEntry


@dataclass(frozen=True)
class Digest:
    """Everything a day folder is made from."""

    day: date
    entries: list[dict[str, Any]]
    reading: Sequence[ReadingEntry]
    notes: Sequence[str]
    meta: dict[str, Any]


def write_day(outbox: Path, digest: Digest) -> Path:
    """Write digest.txt, digest.html and meta.json into OUTBOX/YYYY-MM-DD and return that folder.

    They are written into YYYY-MM-DD.tmp, flushed to the disk, and the folder is then renamed. A .tmp folder of an
    earlier run is replaced, and so is the day itself.
    """
    folder = outbox / digest.day.isoformat()
    unfinished = outbox / f"{digest.day.isoformat()}.tmp"
    outbox.mkdir(parents=True, exist_ok=True)
    _remove(unfinished)
    unfinished.mkdir()
    parts = (digest.entries, digest.day, digest.reading, digest.notes)
    _write(unfinished / "digest.txt", email_render.render_text(*parts))
    _write(unfinished / "digest.html", email_render.render_html(*parts))
    _write(unfinished / "meta.json", json.dumps(digest.meta, indent=2) + "\n")
    _sync_folder(unfinished)
    _remove(folder)
    unfinished.rename(folder)
    _sync_folder(outbox)
    return folder


def add_file(path: Path, text: str) -> None:
    """Put one more file into a finished day, whole or not at all."""
    unfinished = path.with_name(f".{path.name}.tmp")
    _write(unfinished, text)
    keep_file(unfinished, path)


def keep_file(unfinished: Path, path: Path) -> None:
    """Give a file that another program wrote its final name, once its content is on the disk."""
    with unfinished.open("rb") as handle:
        os.fsync(handle.fileno())
    unfinished.replace(path)
    _sync_folder(path.parent)


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        # Without this, a power cut after the rename can leave an empty meta.json, and the day would count as done.
        os.fsync(handle.fileno())


def _sync_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()
