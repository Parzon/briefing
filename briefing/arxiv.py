"""arXiv: build the query URL and parse the Atom feed the API returns."""
from briefing.models import Item

API = "http://export.arxiv.org/api/query"


def query_url(categories: list[str], max_results: int = 50) -> str:
    """URL for the newest submissions in the given categories.

    query_url(["cs.CL", "cs.LG"], 25) ==
    "http://export.arxiv.org/api/query?search_query=cat:cs.CL+OR+cat:cs.LG&sortBy=submittedDate&sortOrder=descending&max_results=25"

    An empty category list raises ValueError.
    """
    raise NotImplementedError


def parse_feed(xml_text: str) -> list[Item]:
    """Parse an arXiv API Atom feed into items, in feed order.

    For each <entry>:
      - source is "arxiv"
      - external_id is the arXiv id without its version: "2612.01234", or "hep-th/9901001" for old ids
      - url is "https://arxiv.org/abs/<external_id>"
      - title and summary have every run of whitespace collapsed to one space, and are stripped
      - published is a timezone-aware UTC datetime from <published>, or None if absent
    Entries without an <id> are skipped. Text that is not well-formed XML raises ValueError.
    """
    raise NotImplementedError
