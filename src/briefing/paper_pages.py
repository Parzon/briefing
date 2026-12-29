"""The licence of a paper and the README of its code, from their web pages."""

import re
from collections.abc import Callable
from datetime import date
from urllib.error import HTTPError

from briefing.models import PaperFacts, PaperPages

MAX_README = 12_000  # characters; what a program needs to run stands near the top
_LICENCE = re.compile(r'<div class="abs-license">\s*<a href="(https?://[^"\s]+)"')
_CODE_LICENCES = (
    ("MIT", r"\bMIT License\b|Permission is hereby granted, free of charge"),
    ("Apache 2.0", r"Apache License"),
    ("GPL", r"GNU (?:AFFERO |LESSER )?GENERAL PUBLIC LICENSE"),
    ("BSD", r"\bBSD\b|Redistribution and use in source and binary forms"),
    ("Creative Commons", r"Creative Commons"),
)


def read_pages(
    facts: PaperFacts, today: date, *, fetch_arxiv: Callable[[str], str], fetch: Callable[[str], str]
) -> PaperPages:
    """Fetch the page of the paper and, when there is code, its README and LICENSE.

    `fetch_arxiv` keeps arXiv's pause. An error there is passed on. A repository without one of the files, or that is
    gone, is normal: that text stays empty.
    """
    licence = _LICENCE.search(fetch_arxiv(f"https://arxiv.org/abs/{facts.arxiv_id}"))
    readme = _first_file(facts.code_url, ("README.md", "readme.md", "README.rst", "README"), fetch)
    code_licence = _first_file(facts.code_url, ("LICENSE", "LICENSE.md", "LICENSE.txt"), fetch)
    return PaperPages(
        arxiv_id=facts.arxiv_id,
        read_on=today,
        licence_url=licence.group(1) if licence else "",
        code_licence=_name_of_licence(code_licence),
        readme=readme[:MAX_README],
    )


def _first_file(code_url: str, names: tuple[str, ...], fetch: Callable[[str], str]) -> str:
    if not code_url:
        return ""
    base = code_url.replace("https://github.com/", "https://raw.githubusercontent.com/", 1)
    for name in names:
        try:
            return fetch(f"{base}/HEAD/{name}")
        except HTTPError as error:
            if error.code != 404:
                raise
        except UnicodeDecodeError:
            return ""
    return ""


def _name_of_licence(text: str) -> str:
    """The name of a known licence in the first lines of a LICENSE file, "other" for another text."""
    if not text.strip():
        return ""
    return next(
        (name for name, pattern in _CODE_LICENCES if re.search(pattern, text[:2000], re.IGNORECASE)), "other"
    )
