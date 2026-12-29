"""One run at a time. The lock belongs to the process, so a power cut or a kill never leaves it behind."""

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class BusyError(RuntimeError):
    """Another process holds the lock."""


@contextmanager
def only_one(path: Path) -> Iterator[None]:
    """Hold the lock file at `path` for the length of the block, or raise BusyError at once.

    The file is created when it is missing and stays there: deleting it would let two runs hold two different files
    of the same name.
    """
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise BusyError(f"another run holds {path}") from error
        yield
