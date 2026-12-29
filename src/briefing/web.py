"""The only module that opens a connection: fetchers for the sources, and the local model."""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

from briefing.ratelimit import SlowDownError

MAX_BODY_BYTES = 10_000_000  # the largest of the five real answers had 0.15 MB on 2026-12-29
MAX_FETCH_SECONDS = 120.0  # for one answer as a whole; `timeout` only limits the wait for the next piece
CHUNK_BYTES = 65_536
PATIENCE_SECONDS = 1800.0  # how long one run waits for a model that is away
RETRY_SECONDS = 20.0
NAME_TIMEOUT_SECONDS = 10.0


class BodyTooLargeError(ValueError):
    """A server sent more than the limit. Nothing of the answer is used."""


class BodyTooSlowError(TimeoutError):
    """A server kept sending for longer than the limit. Nothing of the answer is used."""


def _read_body(response: Any, max_bytes: int, max_seconds: float) -> bytes:
    deadline = time.monotonic() + max_seconds
    chunks: list[bytes] = []
    size = 0
    # read1 gives what has arrived; read would wait for a whole chunk, and the deadline would never be looked at
    while chunk := response.read1(CHUNK_BYTES):
        size += len(chunk)
        if size > max_bytes:
            raise BodyTooLargeError(f"more than {max_bytes} bytes")
        if time.monotonic() > deadline:
            raise BodyTooSlowError(f"more than {max_seconds:.0f} seconds")
        chunks.append(chunk)
    return b"".join(chunks)


def http_fetchers(
    timeout: float = 30.0, *, max_bytes: int = MAX_BODY_BYTES, max_seconds: float = MAX_FETCH_SECONDS
) -> dict[str, Callable[[str], Any]]:
    """Real fetchers for the command line: {"text": fetch_text, "json": fetch_json}. Both GET the
    url with urllib.request (header User-Agent: briefing/1, the given timeout) and decode the body
    as UTF-8; fetch_json also parses it as JSON. Creating them does no network access.

    An answer of more than `max_bytes` raises BodyTooLargeError as soon as the limit is passed, and one that takes
    more than `max_seconds` raises BodyTooSlowError: a source that misbehaves costs itself, not the whole run.
    The answers 429 and 503 raise SlowDownError with the pause that the server asks for."""

    def fetch_text(url: str) -> str:
        request = urllib.request.Request(url, headers={"User-Agent": "briefing/1"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return _read_body(response, max_bytes, max_seconds).decode("utf-8")
        except urllib.error.HTTPError as error:
            if error.code not in (429, 503):
                raise
            asked = error.headers.get("Retry-After", "")
            raise SlowDownError(float(asked) if asked.isdigit() else None) from error

    def fetch_json(url: str) -> dict[str, Any]:
        return json.loads(fetch_text(url))

    return {"text": fetch_text, "json": fetch_json}


class ModelServer:
    """The reader model behind an OpenAI-compatible address. Creating one does no network access."""

    def __init__(
        self,
        url: str = "http://127.0.0.1:9931/v1/chat/completions",
        timeout: float = 600.0,
        *,
        patience_seconds: float = PATIENCE_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._url = url
        self._timeout = timeout
        self._patience_seconds = patience_seconds
        self._sleep = sleep

    def answer(self, prompt: str) -> str:
        """POST {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "reasoning_effort": "low"} and
        return choices[0]["message"]["content"] of the reply.

        Low effort because scoring one item needs little thought: measured on 2026-12-29, the scores were the same as
        at the model's default effort, in 8 seconds instead of 35. The long timeout is for a busy server, which keeps
        requests waiting in line; asking again would only make the line longer.

        A server that is away (no connection, or 503 while it loads or the graphics card is lent out) is asked again
        every RETRY_SECONDS. All questions together wait for at most `patience_seconds`; after that a server that is
        away is an error at once, so a run without a model still ends.
        """
        body = {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "reasoning_effort": "low",
        }
        request = urllib.request.Request(
            self._url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        while True:
            try:
                return _read_json(request, self._timeout)["choices"][0]["message"]["content"]
            except urllib.error.URLError as error:
                if not _is_away(error) or self._patience_seconds <= 0:
                    raise
            self._patience_seconds -= RETRY_SECONDS
            self._sleep(RETRY_SECONDS)

    def name(self) -> str:
        """The name of the model that answers now. Never waits for a server that is away."""
        request = urllib.request.Request(urljoin(self._url, "../models"))
        return str(_read_json(request, NAME_TIMEOUT_SECONDS)["data"][0]["id"])


def http_model(
    url: str = "http://127.0.0.1:9931/v1/chat/completions", timeout: float = 600.0
) -> Callable[[str], str]:
    """Only the `answer` of a ModelServer: a function model(prompt) -> str."""
    return ModelServer(url, timeout).answer


def _read_json(request: urllib.request.Request, timeout: float) -> Any:
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _is_away(error: urllib.error.URLError) -> bool:
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 503
    return isinstance(error.reason, ConnectionRefusedError)
