"""Query analysis, ranking helpers, and token-efficient snippets.

The retrieval layer has two jobs that pull in opposite directions: find the
right evidence, and return as little of it as possible.  This module contains
the pieces that are shared by code search, memory recall, and context packs so
all three rank and trim results the same way.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

_WORD = re.compile(r"[\w./\\-]+", re.UNICODE)
_IDENTIFIER = re.compile(
    r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+",
    re.UNICODE,
)
_SEPARATORS = re.compile(r"[_./\\-]+")

# Common English words carry almost no signal in a code search and only make
# the OR query broader.  Identifier parts are analyzed too, so ``is_ready``
# contributes the full token and ``ready``; the bare stopword ``is`` is dropped.
_STOPWORDS = frozenset(
    """
    a an and are as at be been being but by can could did do does for from had
    has have how i if in into is it its just me my of on or our please should
    so than that the their them then there these they this those to too us was
    we were what when where which who why will with would you your
    """.split()
)

_CATEGORY_BOOST = {
    "decision": 0.9,
    "architecture": 0.85,
    "convention": 0.7,
    "pitfall": 0.8,
    "bug": 0.75,
    "fix": 0.75,
    "discovery": 0.7,
    "unresolved": 0.55,
    "todo": 0.5,
    "progress": 0.15,
    "note": 0.2,
}

_CATEGORY_ALIASES = {
    "adr": "decision",
    "architecture": "architecture",
    "arch": "architecture",
    "choice": "decision",
    "convention": "convention",
    "style": "convention",
    "gotcha": "pitfall",
    "trap": "pitfall",
    "bug": "bug",
    "fix": "fix",
    "bugfix": "fix",
    "finding": "discovery",
    "insight": "discovery",
    "lesson": "discovery",
    "open": "unresolved",
    "blocker": "unresolved",
    "next": "unresolved",
    "task": "progress",
    "summary": "progress",
    "log": "progress",
}


def split_identifier(token: str) -> list[str]:
    """Split ``AuthService.login_user`` into its meaningful sub-tokens."""
    parts: list[str] = []
    for chunk in _SEPARATORS.split(token):
        if not chunk:
            continue
        parts.extend(_IDENTIFIER.findall(chunk))
    return [part for part in parts if part]


def query_terms(query: str, *, max_terms: int = 16) -> list[str]:
    """Return ordered, de-duplicated search terms for a natural query.

    The original token is kept first so an exact symbol lookup still ranks
    above its split parts.  CamelCase and snake_case identifiers also produce
    their components, which lets ``auth service`` find ``AuthService``.
    """
    terms: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        key = value.casefold()
        if not value or key in seen or key in _STOPWORDS:
            return
        if len(value) < 2 and value.casefold() not in {"x", "y"}:
            return
        seen.add(key)
        terms.append(value)

    for token in _WORD.findall(query[:2000]):
        token = token.strip("./\\-")
        if not token:
            continue
        add(token)
        for part in split_identifier(token):
            add(part)
        if len(terms) >= max_terms:
            break
    return terms[:max_terms]


def fts_query(terms: Iterable[str]) -> str:
    """Build a safe FTS5 OR query from analyzed terms."""
    quoted = []
    for term in terms:
        escaped = term.replace('"', '""')
        quoted.append(f'"{escaped}"')
    return " OR ".join(quoted)


def estimate_tokens(text: str) -> int:
    """Approximate token count without shipping a tokenizer.

    Four characters per token is the usual rough estimate for English and
    source code.  It is intentionally conservative for budgeting.
    """
    return max(1, math.ceil(len(text) / 4))


def truncate_text(text: str, max_chars: int, *, marker: str = " …") -> str:
    """Trim text at a word or line boundary and mark the truncation."""
    limit = max(40, int(max_chars))
    if len(text) <= limit:
        return text
    cut = text[: limit - len(marker)]
    boundary = max(cut.rfind("\n"), cut.rfind(" "))
    if boundary >= limit // 2:
        cut = cut[:boundary]
    return cut.rstrip() + marker


def make_snippet(
    content: str,
    terms: Iterable[str],
    *,
    start_line: int = 1,
    max_lines: int = 12,
    max_chars: int = 900,
) -> tuple[str, int]:
    """Return a small window around the first matching line.

    A chunk can be 80 lines long.  Returning all of it for eight files burns
    thousands of tokens before the agent has read anything useful.  The window
    keeps the matching region and its immediate context, and the caller still
    receives the exact line range so it can open the file deliberately.
    """
    lines = content.splitlines()
    if not lines:
        return "", start_line
    wanted = [term.casefold() for term in terms if term]
    match_index = 0
    if wanted:
        for index, line in enumerate(lines):
            folded = line.casefold()
            if any(term in folded for term in wanted):
                match_index = index
                break
    window = max(3, int(max_lines))
    lead = max(1, window // 3)
    first = max(0, match_index - lead)
    last = min(len(lines), first + window)
    first = max(0, last - window)
    snippet = "\n".join(lines[first:last])
    snippet = truncate_text(snippet, max_chars, marker=" …")
    return snippet, start_line + first


def normalize_category(category: str) -> str:
    """Normalize free-form categories to a stable, rankable vocabulary."""
    value = (category or "").strip().casefold().replace(" ", "_")
    if not value:
        return "note"
    return _CATEGORY_ALIASES.get(value, value)[:64]


def category_importance(category: str) -> float:
    """Default importance for a category, used when the caller omits one."""
    normalized = normalize_category(category)
    return {
        "decision": 0.9,
        "architecture": 0.9,
        "pitfall": 0.8,
        "bug": 0.8,
        "fix": 0.8,
        "discovery": 0.75,
        "convention": 0.75,
        "unresolved": 0.6,
        "todo": 0.55,
        "progress": 0.35,
        "note": 0.4,
    }.get(normalized, 0.5)


def category_boost(category: str) -> float:
    """Small ranking boost for categories agents most need to recall."""
    return _CATEGORY_BOOST.get(normalize_category(category), 0.25)


def token_set(text: str) -> set[str]:
    """Normalized token set used for near-duplicate memory detection."""
    return {term.casefold() for term in query_terms(text, max_terms=200)}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)
