"""OpenAlex: which computer science papers of the year are cited most. A slow list, worth a look once a month."""

from datetime import UTC, date, datetime, time

from briefing.models import Item

API = "https://api.openalex.org/works"
COMPUTER_SCIENCE = 17


def most_cited_url(year: int) -> str:
    """The 25 most cited articles and preprints of a year."""
    return (
        f"{API}?filter=publication_year:{year},primary_topic.field.id:{COMPUTER_SCIENCE},type:article|preprint"
        "&sort=cited_by_count:desc&per-page=25&select=id,doi,display_name,cited_by_count,abstract_inverted_index"
    )


def parse_works(payload: object, seen_on: date) -> list[Item]:
    """The papers of an answer. `published` is `seen_on`, the day on which it entered this list: the paper itself is
    months old by then. Works without a DOI or a title are left out; another kind of answer raises ValueError."""
    works = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(works, list):
        raise ValueError("the answer has no list of results")
    items = []
    for work in works:
        if not isinstance(work, dict):
            continue
        doi, title, cited = work.get("doi"), work.get("display_name"), work.get("cited_by_count")
        if not isinstance(doi, str) or not doi.startswith("https://doi.org/") or not title:
            continue
        items.append(
            Item(
                source="openalex",
                url=_arxiv_address(doi),
                title=" ".join(str(title).split()),
                summary=_abstract(work.get("abstract_inverted_index")),
                published=datetime.combine(seen_on, time.min, tzinfo=UTC),
                external_id=str(work.get("id") or ""),
                tags=(f"cited {cited} times",) if isinstance(cited, int) else (),
            )
        )
    return items


def _arxiv_address(doi: str) -> str:
    prefix = "https://doi.org/10.48550/arxiv."
    return f"https://arxiv.org/abs/{doi[len(prefix) :]}" if doi.lower().startswith(prefix) else doi


def _abstract(index: object) -> str:
    """The abstract, which OpenAlex gives as {word: [positions]}."""
    if not isinstance(index, dict):
        return ""
    placed = [
        (position, word)
        for word, positions in index.items()
        if isinstance(positions, list)
        for position in positions
    ]
    return " ".join(word for _, word in sorted(placed))
