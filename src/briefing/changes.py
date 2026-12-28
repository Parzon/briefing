"""Watch a web page: turn its HTML into text blocks and compare two snapshots.

    old = html_blocks(yesterday_html)
    new = html_blocks(today_html)
    for change in compare(old, new):
        print(change.kind, change.old, "->", change.new)

compare_pages(old_html, new_html) does both steps. Standard library only (html.parser, re).
Page text is untrusted: it is only read and compared, never executed or followed.
"""

import re
from dataclasses import dataclass
from html.parser import HTMLParser

# Tags whose start or end tag ends the current block.
BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "html",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)
# Tags that never have content or an end tag; they are never put on the open-element stack.
VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
# Elements whose whole content is skipped.
SKIP_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "title",
        "svg",
        "iframe",
        "object",
        "nav",
        "header",
        "footer",
        "aside",
        "form",
        "button",
    }
)
SKIP_ROLES = frozenset({"navigation", "banner", "contentinfo", "search"})
SKIP_CLASSES = frozenset({"nav", "navbar", "menu", "breadcrumb", "cookie-banner", "sr-only"})
# A start tag of one of these first closes the innermost open element if it has the same name.
AUTO_CLOSE = frozenset({"p", "li", "dt", "dd", "tr", "td", "th", "option"})

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
# (pattern, replacement), applied in this order by volatile_key.
VOLATILE = [
    (
        re.compile(
            r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
            r"(?:Z|[+-][0-9]{2}:?[0-9]{2})?)?\b"
        ),
        "<date>",
    ),
    (re.compile(r"\b" + _MONTH + r" [0-9]{1,2}(?:st|nd|rd|th)?,? [0-9]{4}\b", re.IGNORECASE), "<date>"),
    (re.compile(r"\b[0-9]{1,2} " + _MONTH + r",? [0-9]{4}\b", re.IGNORECASE), "<date>"),
    (re.compile(r"\b[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?: ?[ap]m\b)?", re.IGNORECASE), "<time>"),
    (
        re.compile(r"\b(?:[0-9]+|an?|one) (?:second|minute|hour|day|week|month|year)s? ago\b", re.IGNORECASE),
        "<ago>",
    ),
    (
        re.compile(
            r"\b[0-9][0-9,.]*[km]? (?=(?:views?|likes?|comments?|followers?|stars?|downloads?"
            r"|reviews?|shares?|visitors?|subscribers?)\b)",
            re.IGNORECASE,
        ),
        "<n> ",
    ),
]


def _clean_block_text(text: str) -> str:
    cleaned: list[str] = []
    for ch in text:
        if ch.isspace():
            if cleaned and cleaned[-1] != " ":
                cleaned.append(" ")
        else:
            cleaned.append(ch)
    if cleaned and cleaned[-1] == " ":
        cleaned.pop()
    return "".join(cleaned)


def _aria_hidden_hides(value: str | None) -> bool:
    return value is not None and value.strip().lower() == "true"


def _role_hides(value: str | None) -> bool:
    return value is not None and value.strip().lower() in SKIP_ROLES


def _class_hides(value: str | None) -> bool:
    return value is not None and any(token.lower() in SKIP_CLASSES for token in value.split())


def _style_hides(value: str | None) -> bool:
    if value is None:
        return False
    compact = "".join(ch for ch in value.lower() if not ch.isspace())
    return "display:none" in compact or "visibility:hidden" in compact


def _attribute_hides(name: str, value: str | None) -> bool:
    if name == "hidden":
        return True
    if name == "aria-hidden":
        return _aria_hidden_hides(value)
    if name == "role":
        return _role_hides(value)
    if name == "class":
        return _class_hides(value)
    if name == "style":
        return _style_hides(value)
    return False


def _is_hidden(tag: str, attrs: list[tuple[str, str | None]]) -> bool:
    return tag in SKIP_TAGS or any(_attribute_hides(name, value) for name, value in attrs)


class _BlockParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._pieces: list[str] = []
        self._stack: list[tuple[str, bool]] = []

    def _flush(self) -> None:
        if not self._pieces:
            return
        text = "".join(self._pieces)
        self._pieces = []
        block = _clean_block_text(text)
        if block:
            self.blocks.append(block)

    def _pop_auto_closed_element(self, tag: str) -> None:
        if tag in AUTO_CLOSE and self._stack and self._stack[-1][0] == tag:
            self._stack.pop()

    def _push_element(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in VOID_TAGS:
            self._stack.append((tag, _is_hidden(tag, attrs)))

    def _close_open_element(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def _inside_hidden_element(self) -> bool:
        return any(hidden for _, hidden in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._pop_auto_closed_element(tag)
        if tag in BLOCK_TAGS:
            self._flush()
        self._push_element(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in BLOCK_TAGS:
            self._flush()
        self._close_open_element(tag)

    def handle_data(self, data: str) -> None:
        if self._inside_hidden_element():
            return
        self._pieces.append(data)


def html_blocks(html: str) -> list[str]:
    """The visible text of the page as a list of blocks, in document order.

    Parse with html.parser.HTMLParser(convert_charrefs=True), which decodes entities such as
    &amp; &lt; &#8217; and &nbsp; inside text. Tag and attribute names arrive lower-cased.
    Comments, the doctype and attribute values (alt, title, ...) never give text.

    Open elements are kept on a stack:
    - A start tag in AUTO_CLOSE first closes the innermost open element if that element has the
      same tag name (`<li>a<li>b` gives two sibling items; `<li>a<b>x<li>c` does not close the
      first li, because the innermost open element is b).
    - Tags in VOID_TAGS are never pushed. Every other start tag is pushed.
    - An end tag closes the innermost open element with that name and every element opened after
      it (unclosed children are closed implicitly). An end tag with no open element of that name
      is ignored. Elements still open at the end of the input are closed there.
    - A self-closing tag such as `<div/>` or `<nav/>` is a start tag immediately followed by its
      end tag (this is what HTMLParser does by default).

    An element is hidden, and all text inside it is skipped, when any of these holds:
    - its tag is in SKIP_TAGS (script, style, nav, header, footer, ...);
    - it has a `hidden` attribute (any value, or none);
    - its `aria-hidden` value, stripped and lower-cased, is "true";
    - its `role` value, stripped and lower-cased, is in SKIP_ROLES;
    - one of its class names (the `class` value split on whitespace), lower-cased, is exactly
      in SKIP_CLASSES (so class "menu" hides, but "menu-item" or "main-nav" do not);
    - its `style` value, lower-cased with all whitespace removed, contains "display:none" or
      "visibility:hidden".
    Text is skipped while any open element is hidden. An unclosed hidden element hides the rest
    of the document.

    Blocks: every start tag and every end tag whose name is in BLOCK_TAGS ends the current block
    (also when the tag is a void tag such as br or hr, and also when it is hidden or unmatched).
    The text pieces collected since the previous block end are joined exactly as they are, with
    nothing added between them: inline tags and comments add no space, so `Hel<b>lo</b>` and
    `Hel<!-- x -->lo` both give "Hello". The joined text is then cleaned: every run of whitespace
    (characters for which str.isspace() is true, which includes the non-breaking space from
    &nbsp;) becomes one space, and leading and trailing whitespace is removed. If nothing is left
    the block is dropped; otherwise it is added. The text after the last tag is a block too.
    Repeated blocks are all kept.
    """

    parser = _BlockParser()
    parser.feed(html)
    parser.close()
    parser._flush()
    return parser.blocks


def volatile_key(block: str) -> str:
    """The block with volatile parts replaced, used to decide whether two blocks are the same.

    Apply each (pattern, replacement) of VOLATILE in order: text = pattern.sub(replacement, text).
    Nothing else changes (case and punctuation are kept).

    volatile_key("Updated 2026-12-28T09:30:00Z, 1,204 views") == "Updated <date>, <n> views"
    volatile_key("Posted Dec 3, 2026 at 10:30 pm, 3 hours ago") == "Posted <date> at <time>, <ago>"
    """
    text = block
    for pattern, replacement in VOLATILE:
        text = pattern.sub(replacement, text)
    return text


def _word_set(block: str) -> set[str]:
    return set(volatile_key(block).lower().split())


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of the word sets of two blocks.

    The words of a block are volatile_key(block).lower().split(), as a set.
    Returns len(A & B) / len(A | B), or 0.0 when both sets are empty.
    similarity("Price: $10 per month", "price: $12 per month") == 3 / 5
    """
    a_words = _word_set(a)
    b_words = _word_set(b)
    union = a_words | b_words
    if not union:
        return 0.0
    return len(a_words & b_words) / len(union)


@dataclass(frozen=True)
class Change:
    """One difference between two snapshots.

    kind is "added" (old and old_index are None), "removed" (new and new_index are None) or
    "changed" (all four set). old and new hold the original block text, not the volatile key.
    """

    kind: str
    old: str | None
    new: str | None
    old_index: int | None
    new_index: int | None


def _group_indices_by_volatile_key(blocks: list[str]) -> dict[str, list[int]]:
    grouped: dict[str, list[int]] = {}
    for index, block in enumerate(blocks):
        grouped.setdefault(volatile_key(block), []).append(index)
    return grouped


def _find_exact_matches(
    old_by_key: dict[str, list[int]], new_by_key: dict[str, list[int]]
) -> tuple[set[int], set[int]]:
    matched_old: set[int] = set()
    matched_new: set[int] = set()
    for key, old_indices in old_by_key.items():
        new_indices = new_by_key.get(key)
        if not new_indices:
            continue
        for i, j in zip(old_indices, new_indices, strict=False):
            matched_old.add(i)
            matched_new.add(j)
    return matched_old, matched_new


def _unmatched_block_indices(block_count: int, matched: set[int]) -> list[int]:
    return [index for index in range(block_count) if index not in matched]


def _find_similarity_candidates(
    old_blocks: list[str],
    new_blocks: list[str],
    unmatched_old: list[int],
    unmatched_new: list[int],
) -> list[tuple[float, int, int]]:
    candidates: list[tuple[float, int, int]] = []
    for i in unmatched_old:
        for j in unmatched_new:
            score = similarity(old_blocks[i], new_blocks[j])
            if score >= 0.5:
                candidates.append((score, i, j))
    candidates.sort(key=lambda candidate: (-candidate[0], candidate[1], candidate[2]))
    return candidates


def _take_changed_pairs(
    old_blocks: list[str],
    new_blocks: list[str],
    candidates: list[tuple[float, int, int]],
) -> tuple[list[Change], set[int], set[int]]:
    used_old: set[int] = set()
    used_new: set[int] = set()
    changed: list[Change] = []
    for _score, i, j in candidates:
        if i in used_old or j in used_new:
            continue
        used_old.add(i)
        used_new.add(j)
        changed.append(Change("changed", old_blocks[i], new_blocks[j], i, j))
    return changed, used_old, used_new


def _make_added_changes(new_blocks: list[str], unmatched_new: list[int], used_new: set[int]) -> list[Change]:
    return [Change("added", None, new_blocks[j], None, j) for j in unmatched_new if j not in used_new]


def _make_removed_changes(
    old_blocks: list[str], unmatched_old: list[int], used_old: set[int]
) -> list[Change]:
    return [Change("removed", old_blocks[i], None, i, None) for i in unmatched_old if i not in used_old]


def _new_index_sort_key(change: Change) -> int:
    return change.new_index if change.new_index is not None else -1


def _old_index_sort_key(change: Change) -> int:
    return change.old_index if change.old_index is not None else -1


def _order_changes(changed: list[Change], added: list[Change], removed: list[Change]) -> list[Change]:
    result = sorted(changed + added, key=_new_index_sort_key)
    result.extend(sorted(removed, key=_old_index_sort_key))
    return result


def compare(old_blocks: list[str], new_blocks: list[str]) -> list[Change]:
    """The differences between two lists of blocks.

    1. Same blocks. Two blocks are the same when their volatile_key values are equal (exact,
       case-sensitive comparison). For every key, the k-th old block with that key is matched with
       the k-th new block with that key (k = 1, 2, ...), in list order. Matched blocks are not
       reported, wherever they are in the lists: a block that only moved, or whose only difference
       is volatile (a date, a time, a counter), is not a change.
    2. Changed blocks. Among the old blocks and new blocks left unmatched by step 1, every pair
       (old i, new j) with similarity(old, new) >= 0.5 is a candidate. Candidates are taken
       greedily: highest similarity first; ties by lower old index, then lower new index. A
       candidate is skipped when its old or new block is already used. Each taken pair is a
       "changed" Change.
    3. What is still unmatched is "removed" (old blocks) or "added" (new blocks).

    Order of the result: all "changed" and "added" changes sorted by new_index, then all
    "removed" changes sorted by old_index.
    """
    old_by_key = _group_indices_by_volatile_key(old_blocks)
    new_by_key = _group_indices_by_volatile_key(new_blocks)
    matched_old, matched_new = _find_exact_matches(old_by_key, new_by_key)
    unmatched_old = _unmatched_block_indices(len(old_blocks), matched_old)
    unmatched_new = _unmatched_block_indices(len(new_blocks), matched_new)
    candidates = _find_similarity_candidates(old_blocks, new_blocks, unmatched_old, unmatched_new)
    changed, used_old, used_new = _take_changed_pairs(old_blocks, new_blocks, candidates)
    added = _make_added_changes(new_blocks, unmatched_new, used_new)
    removed = _make_removed_changes(old_blocks, unmatched_old, used_old)
    return _order_changes(changed, added, removed)


def compare_pages(old_html: str, new_html: str) -> list[Change]:
    """compare(html_blocks(old_html), html_blocks(new_html))."""
    return compare(html_blocks(old_html), html_blocks(new_html))
