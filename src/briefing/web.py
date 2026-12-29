"""The only module that opens a connection: fetchers for the sources and the reader model."""

import json
import urllib.request
from collections.abc import Callable
from typing import Any


def http_fetchers(timeout: float = 30.0) -> dict[str, Callable[[str], Any]]:
    """Real fetchers for the command line: {"text": fetch_text, "json": fetch_json}. Both GET the
    url with urllib.request (header User-Agent: briefing/1, the given timeout) and decode the body
    as UTF-8; fetch_json also parses it as JSON. Creating them does no network access."""

    def fetch_text(url: str) -> str:
        request = urllib.request.Request(url, headers={"User-Agent": "briefing/1"})
        response = urllib.request.urlopen(request, timeout=timeout)
        try:
            return response.read().decode("utf-8")
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()

    def fetch_json(url: str) -> dict[str, Any]:
        return json.loads(fetch_text(url))

    return {"text": fetch_text, "json": fetch_json}


def http_model(
    url: str = "http://127.0.0.1:9931/v1/chat/completions", timeout: float = 120.0
) -> Callable[[str], str]:
    """The real reader model for the command line: a function model(prompt) -> str that POSTs
    {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "reasoning_effort": "low"} as JSON
    to an OpenAI-compatible chat endpoint and returns choices[0]["message"]["content"] of the reply.
    Low effort because scoring one item needs little thought: measured on 2026-12-29, the scores were the same as
    at the model's default effort, in 8 seconds instead of 35.
    Creating it does no network access."""

    def model(prompt: str) -> str:
        payload = json.dumps(
            {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
                "reasoning_effort": "low",
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response = urllib.request.urlopen(request, timeout=timeout)
        try:
            data = json.loads(response.read().decode("utf-8"))
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()
        return data["choices"][0]["message"]["content"]

    return model
