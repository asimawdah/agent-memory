"""Token-efficient text renderers for retrieval responses.

An MCP client reads text, not a Python dict.  Serializing results as JSON spends
tokens on key names, braces, quotes, and repeated project metadata before the
agent sees any evidence.  These renderers keep the parts an agent acts on
(relative path, exact line range, a small snippet, symbol name, memory content)
and drop the rest.

Every renderer enforces a character budget.  A response therefore cannot grow
with the size of the repository, the number of matches, or the length of a
memory.  The JSON shape remains available for programmatic callers.
"""

from __future__ import annotations

from .search import truncate_text

DEFAULT_SEARCH_CHARS = 900
DEFAULT_LOCATION_CHARS = 600
DEFAULT_RECALL_CHARS = 700
DEFAULT_SNIPPET_CHARS = 200
DEFAULT_MEMORY_CHARS = 160
DEFAULT_SNIPPET_LINES = 4

_FORMATS = frozenset({"compact", "locations", "json"})


def normalize_format(value: str | None) -> str:
    """Validate a response format, defaulting to the token-efficient one."""
    candidate = (value or "compact").strip().casefold()
    if candidate not in _FORMATS:
        raise ValueError(
            f"Unknown response format: {value!r}. "
            f"Choose one of: {', '.join(sorted(_FORMATS))}."
        )
    return candidate


def _one_line(text: object, limit: int) -> str:
    value = " ".join(str(text or "").split())
    if not value:
        return ""
    return truncate_text(value, max(40, int(limit)), marker="…")


def _date(value: object) -> str:
    return str(value or "")[:10]


def _number(value: object) -> str:
    number = int(value or 0)
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f}m".replace(".0m", "m")
    if number >= 1_000:
        return f"{number / 1_000:.1f}k".replace(".0k", "k")
    return str(number)


class _Budget:
    """Append text blocks while staying inside a hard character budget."""

    def __init__(self, max_chars: int):
        self.max_chars = max(200, int(max_chars))
        self.parts: list[str] = []
        self.size = 0
        self.truncated = False

    def add(self, text: str) -> bool:
        value = text.rstrip("\n")
        if not value:
            return True
        cost = len(value) + (1 if self.parts else 0)
        if self.size + cost > self.max_chars:
            self.truncated = True
            return False
        self.parts.append(value)
        self.size += cost
        return True

    def add_block(self, header: str, body: str) -> bool:
        """Add ``header`` plus a body, trimming the body to the remaining room."""
        if not body:
            return self.add(header)
        full = f"{header}\n{body}"
        if self.add(full):
            return True
        remaining = self.max_chars - self.size - len(header) - 2
        if remaining < 80:
            self.truncated = True
            return False
        clipped = truncate_text(body, remaining, marker="…")
        if not clipped or clipped == "…":
            self.truncated = True
            return False
        self.truncated = True
        return self.add(f"{header}\n{clipped}")

    def text(self) -> str:
        value = "\n".join(self.parts)
        if self.truncated:
            if not value:
                return "…"
            if len(value) + 2 > self.max_chars:
                value = value[: self.max_chars - 1].rstrip() + "…"
            else:
                value = f"{value}\n…"
        return value


def _counts(files: int, symbols: int, memories: int, dependencies: int = 0) -> str:
    parts = []
    if files:
        parts.append(f"{files}f")
    if symbols:
        parts.append(f"{symbols}s")
    if memories:
        parts.append(f"{memories}m")
    if dependencies:
        parts.append(f"{dependencies}d")
    return " ".join(parts)


def _identity(project: object, counts: str) -> str:
    name = str(project or "").strip()
    header = f"# amom:{name}" if name else "# amom"
    return f"{header} · {counts}" if counts else header


def _structure_line(structure: object) -> str:
    if not isinstance(structure, dict):
        return ""
    parts = [
        f"{int(structure.get('file_count') or 0)}f",
        f"{_number(structure.get('total_lines'))}L",
    ]
    languages = structure.get("languages")
    if isinstance(languages, dict) and languages:
        top = []
        for name, data in list(languages.items())[:3]:
            files = data.get("files", 0) if isinstance(data, dict) else data
            top.append(f"{name}:{files}")
        parts.append(" ".join(str(item) for item in top))
    directories = structure.get("directories")
    if isinstance(directories, dict) and directories:
        parts.append("top:" + ",".join(str(name) for name in list(directories)[:3]))
    entry_points = structure.get("entry_points")
    if isinstance(entry_points, list) and entry_points:
        parts.append(
            "entry:" + ",".join(str(item) for item in entry_points[:2])
        )
    return " · ".join(parts)


def _clip_snippet(
    snippet: object,
    *,
    max_lines: int,
    max_chars: int,
) -> str:
    value = str(snippet or "").strip("\n")
    if not value:
        return ""
    lines = value.splitlines()
    if len(lines) > max_lines:
        value = "\n".join(lines[:max_lines])
    return truncate_text(value, max_chars, marker=" …")


def _file_block(
    item: dict,
    *,
    detail: str,
    max_lines: int,
    max_chars: int,
) -> tuple[str, str, int, int]:
    path = str(item.get("path") or "?")
    start = int(item.get("start_line") or 0)
    original_end = int(item.get("end_line") or start)
    snippet = ""
    if detail == "compact":
        snippet = _clip_snippet(
            item.get("snippet") or item.get("content"),
            max_lines=max_lines,
            max_chars=max_chars,
        )
    end = start + snippet.count("\n") if snippet else original_end
    return f"F {path}:{start}-{end}", snippet, start, end


def _symbol_line(item: dict, *, detail: str) -> str:
    name = str(item.get("qualified_name") or item.get("name") or "?")
    kind = str(item.get("kind") or "?")
    path = str(item.get("path") or "?")
    line = int(item.get("start_line") or 0)
    value = f"S {name} {kind} {path}:{line}"
    if detail == "compact":
        signature = _one_line(item.get("signature"), 100)
        if signature and signature != name:
            value += f" · {signature}"
    return value


def _memory_line(item: dict, *, detail: str, content_chars: int) -> str:
    memory_id = item.get("id")
    category = str(item.get("category") or "note")
    prefix = f"M #{memory_id} {category}"
    if detail == "locations":
        content = _one_line(item.get("content"), 60)
        return f"{prefix}: {content}" if content else prefix
    date = _date(item.get("updated_at") or item.get("created_at"))
    if date:
        prefix += f" {date}"
    content = _one_line(item.get("content"), content_chars)
    return f"{prefix}: {content}" if content else prefix


def _dependency_line(item: dict) -> str:
    source = str(item.get("source") or "?")
    target = str(item.get("target") or "?")
    line = int(item.get("source_line") or 0)
    return f"D {source} -> {target}:{line}" if line else f"D {source} -> {target}"


def _event_line(item: dict) -> str:
    kind = str(item.get("kind") or "event")
    summary = _one_line(item.get("summary"), 100)
    date = _date(item.get("created_at"))
    value = f"E {kind}: {summary}" if summary else f"E {kind}"
    return f"{value} · {date}" if date else value


def _covered_by_files(symbol: dict, files: list[dict]) -> bool:
    path = symbol.get("path")
    start = int(symbol.get("start_line") or 0)
    for item in files:
        if item.get("path") != path:
            continue
        if int(item.get("start_line") or 0) <= start <= int(item.get("end_line") or 0):
            return True
    return False


def _render_items(
    budget: _Budget,
    payload: dict,
    *,
    detail: str,
    max_files: int,
    snippet_files: int,
    max_symbols: int,
    max_memories: int,
    max_lines: int,
    snippet_chars: int,
    memory_chars: int,
    max_dependencies: int,
    max_events: int,
) -> None:
    files = payload.get("files") or []
    symbols = payload.get("symbols") or []
    memories = payload.get("memories") or []

    # Only the first few hits carry a snippet. The rest are locations: the
    # agent gets cheap alternative coordinates without paying for duplicate
    # code windows.
    rendered_files: list[dict] = []
    for index, item in enumerate(files[:max_files]):
        file_detail = (
            "compact"
            if detail == "compact" and index < snippet_files
            else "locations"
        )
        header, snippet, start, end = _file_block(
            item,
            detail=file_detail,
            max_lines=max_lines,
            max_chars=snippet_chars,
        )
        if not budget.add_block(header, snippet):
            break
        rendered_files.append(
            {"path": item.get("path"), "start_line": start, "end_line": end}
        )

    shown_symbols = 0
    for item in symbols:
        if shown_symbols >= max_symbols:
            break
        # A symbol inside an already-rendered file range is redundant in both
        # formats: the path and line range already point at it.
        if _covered_by_files(item, rendered_files):
            continue
        if not budget.add(_symbol_line(item, detail=detail)):
            break
        shown_symbols += 1

    for item in memories[:max_memories]:
        if not budget.add(
            _memory_line(item, detail=detail, content_chars=memory_chars)
        ):
            break

    if max_dependencies:
        for item in (payload.get("dependencies") or [])[:max_dependencies]:
            if not budget.add(_dependency_line(item)):
                break

    if max_events:
        for item in (payload.get("recent_events") or [])[:max_events]:
            if not budget.add(_event_line(item)):
                break


def _warning(budget: _Budget, payload: dict) -> None:
    warning = payload.get("warning")
    if warning:
        budget.add(f"! {_one_line(warning, 220)}")


def render_search(
    payload: dict,
    *,
    detail: str = "compact",
    max_chars: int = DEFAULT_SEARCH_CHARS,
    max_files: int = 3,
    snippet_files: int = 1,
    max_symbols: int = 2,
    max_memories: int = 2,
    max_lines: int = DEFAULT_SNIPPET_LINES,
    snippet_chars: int = DEFAULT_SNIPPET_CHARS,
    memory_chars: int = DEFAULT_MEMORY_CHARS,
) -> str:
    """Render a search payload as compact text.

    ``detail="locations"`` drops snippets entirely and returns only paths,
    line ranges, and memory identifiers.  It is the cheapest useful response
    when an agent already knows what to open.
    """
    detail = "locations" if detail == "locations" else "compact"
    files = payload.get("files") or []
    symbols = payload.get("symbols") or []
    memories = payload.get("memories") or []
    budget = _Budget(
        DEFAULT_LOCATION_CHARS if detail == "locations" else max_chars
    )
    budget.add(_identity(payload.get("project"), _counts(len(files), len(symbols), len(memories))))
    if not files and not symbols and not memories and not payload.get("warning"):
        budget.add("no matches")
        return budget.text()
    _warning(budget, payload)
    _render_items(
        budget,
        payload,
        detail=detail,
        max_files=max_files,
        snippet_files=snippet_files,
        max_symbols=max_symbols,
        max_memories=max_memories,
        max_lines=max_lines,
        snippet_chars=snippet_chars,
        memory_chars=memory_chars,
        max_dependencies=0,
        max_events=0,
    )
    return budget.text()


def render_context(
    payload: dict,
    *,
    detail: str = "compact",
    max_chars: int = DEFAULT_SEARCH_CHARS,
    max_files: int = 3,
    snippet_files: int = 1,
    max_symbols: int = 2,
    max_memories: int = 2,
    max_dependencies: int = 2,
    max_events: int = 1,
    max_lines: int = DEFAULT_SNIPPET_LINES,
    snippet_chars: int = DEFAULT_SNIPPET_CHARS,
    memory_chars: int = DEFAULT_MEMORY_CHARS,
) -> str:
    """Render a task context pack as compact text."""
    detail = "locations" if detail == "locations" else "compact"
    files = payload.get("files") or []
    symbols = payload.get("symbols") or []
    memories = payload.get("memories") or []
    budget = _Budget(max_chars)
    counts = _counts(len(files), len(symbols), len(memories), len(payload.get("dependencies") or []))
    structure = _structure_line(payload.get("structure"))
    header = _identity(payload.get("project"), counts)
    if structure:
        header = f"{header} · {structure}"
    budget.add(header)
    query = _one_line(payload.get("query"), 160)
    if query:
        budget.add(f"q: {query}")
    _warning(budget, payload)
    _render_items(
        budget,
        payload,
        detail=detail,
        max_files=max_files,
        snippet_files=snippet_files,
        max_symbols=max_symbols,
        max_memories=max_memories,
        max_lines=max_lines,
        snippet_chars=snippet_chars,
        memory_chars=memory_chars,
        max_dependencies=max_dependencies,
        max_events=max_events,
    )
    return budget.text()


def render_recall(
    memories: list[dict],
    *,
    project: object = "",
    detail: str = "compact",
    max_chars: int = DEFAULT_RECALL_CHARS,
    max_memories: int = 3,
    memory_chars: int = DEFAULT_MEMORY_CHARS,
    warning: str | None = None,
) -> str:
    """Render memory-only results without code-search metadata."""
    detail = "locations" if detail == "locations" else "compact"
    budget = _Budget(DEFAULT_LOCATION_CHARS if detail == "locations" else max_chars)
    budget.add(_identity(project, _counts(0, 0, len(memories))))
    if warning:
        budget.add(f"! {_one_line(warning, 220)}")
    if not memories and not warning:
        budget.add("no matches")
        return budget.text()
    for item in memories[:max_memories]:
        if not budget.add(
            _memory_line(item, detail=detail, content_chars=memory_chars)
        ):
            break
    return budget.text()
