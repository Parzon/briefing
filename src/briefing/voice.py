"""Hand a text to the voice program and take back a sound file. Nothing here knows which voice it is.

The program is called as `COMMAND --out FILE.wav` with the text on standard input, which is how `cpu-voice speak` works.
It ends with 0, or with another code and one sentence on standard error.
"""

import os
import subprocess
import wave
from collections.abc import Sequence
from pathlib import Path

from briefing.outbox import keep_file

MAX_SECONDS = 1800.0  # speaking five minutes on a busy processor may take longer than the five minutes


class VoiceError(RuntimeError):
    """No sound was made. The message says why, in one line."""


def speak(command: Sequence[str], text: str, path: Path, max_seconds: float = MAX_SECONDS) -> float:
    """Write `text`, spoken, to `path` and return its length in seconds. A failure leaves no file at `path`."""
    unfinished = path.with_name(f".{path.stem}.tmp.wav")
    program = os.path.expanduser(command[0])
    try:
        done = subprocess.run(
            [program, *command[1:], "--out", str(unfinished)],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=max_seconds,
            check=False,
            env={
                **os.environ,
                "CUDA_VISIBLE_DEVICES": "",
            },  # speech runs on the processor, never on the graphics card
        )
    except OSError as error:
        raise VoiceError(f"{command[0]} cannot be started: {type(error).__name__}") from error
    except subprocess.TimeoutExpired as error:
        raise VoiceError(f"{command[0]} took longer than {max_seconds:.0f} seconds") from error
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise VoiceError(
            f"{command[0]} ended with {done.returncode}: {said[-1][:200] if said else 'no message'}"
        )
    seconds = _length(unfinished)
    keep_file(unfinished, path)
    return seconds


def _length(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as sound:
            seconds = sound.getnframes() / sound.getframerate()
    except (OSError, EOFError, wave.Error) as error:
        raise VoiceError(f"the voice left no sound file that can be read: {type(error).__name__}") from error
    if seconds <= 0:
        raise VoiceError("the voice left an empty sound file")
    return seconds
