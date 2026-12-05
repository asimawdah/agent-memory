"""Evidence-backed search, compact snippets, and memory quality controls."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .database import Database
from .search import (
    category_boost,
    category_importance,
    fts_query,
    jaccard,
    make_snippet,
    normalize_category,
    query_terms,
    token_set,
    truncate_text,
)
from .structure import structure_from_index, structure_summary

_MAX_MEMORY_CHARS = 20_000
_DEFAULT_SNIPPET_CHARS = 900
_DEFAULT_SNIPPET_LINES = 12
_DEFAULT_MEMORY_CHARS = 600


def _clamp_limit(limit: int) -> int:
    return max(1, min(int(limit), 50))


def _decode_tags(raw: object) -> list[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if not raw:
        return []
    try:
        value = json.loads(str(raw))
    except (json.JSONDecodeError, TypeError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _diversify(items: list[dict], *, max_per_path: int, limit: int) -> list[dict]:
    """Keep several useful hits without letting one file fill the whole result."""
    counts: dict[str, int] = {}
    kept: list[dict] = []
    for item in items:
        path = item.get("path", "")
        if counts.get(path, 0) >= max_per_path:
            continue
        counts[path] = counts.get(path, 0) + 1
        kept.append(item)
        if len(kept) >= limit:
            break
    return kept


def search_code(
    database: Database,
    root: str | Path,
    query: str,
    limit: int = 8,
    *,
    include_content: bool = False,
    max_chars: int = _DEFAULT_SNIPPET_CHARS,
    max_lines: int = _DEFAULT_SNIPPET_LINES,
) -> dict:
    """Search indexed chunks and symbols, returning compact evidence.

    By default each code hit carries a small snippet centred on the first
    matching line rather than the whole 80-line chunk.  ``include_content``
    remains available for callers that explicitly want the full chunk.
    ``max_lines`` bounds the snippet before ``max_chars`` is applied.
    """
    project = database.get_project(root)
    resolved_root = str(Path(root).resolve())
    if not project:
        return {
            "project": resolved_root,
            "project_root": resolved_root,
            "project_id": None,
            "files": [],
            "symbols": [],
            "returned": 0,
        }
    identity = {
        "project": project["name"],
        "project_root": project["root"],
        "project_id": project["id"],
    }
    terms = query_terms(query)
    fts = fts_query(terms)
    if not terms or not fts:
        return {**identity, "files": [], "symbols": [], "returned": 0}

    fetch = min(50, max(1, int(limit)) * 4)
    with database.connect() as connection:
        chunk_rows = connection.execute(
            """SELECT f.path, f.language, c.start_line, c.end_line, c.content,
                      bm25(chunk_fts, 5.0, 1.0) AS rank
               FROM chunk_fts JOIN chunks c ON c.id=chunk_fts.rowid
               JOIN files f ON f.id=c.file_id
               WHERE chunk_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts, project["id"], fetch),
        ).fetchall()
        symbol_rows = connection.execute(
            """SELECT s.name, s.qualified_name, s.kind, f.path,
                      s.start_line, s.end_line, s.signature,
                      bm25(symbol_fts, 1.0, 3.0, 1.0) AS rank
               FROM symbol_fts JOIN symbols s ON s.id=symbol_fts.rowid
               JOIN files f ON f.id=s.file_id
               WHERE symbol_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts, project["id"], fetch),
        ).fetchall()

    term_keys = [term.casefold() for term in terms]
    files: list[dict] = []
    for row in chunk_rows:
        score = -float(row["rank"])
        folded_path = row["path"].casefold()
        score += sum(0.7 for term in term_keys if term in folded_path)
        snippet, snippet_start = make_snippet(
            row["content"],
            terms,
            start_line=row["start_line"],
            max_lines=max_lines,
            max_chars=max_chars,
        )
        item = {
            "path": row["path"],
            "language": row["language"],
            "start_line": snippet_start,
            "end_line": snippet_start + snippet.count("\n"),
            "snippet": snippet,
            "score": round(score, 3),
        }
        if include_content:
            item["content"] = truncate_text(row["content"], max_chars * 4)
            item["chunk_start_line"] = row["start_line"]
            item["chunk_end_line"] = row["end_line"]
        files.append(item)
    files.sort(key=lambda item: item["score"], reverse=True)
    files = _diversify(files, max_per_path=2, limit=_clamp_limit(limit))

    symbols: list[dict] = []
    for row in symbol_rows:
        name = row["name"].casefold()
        score = -float(row["rank"])
        if name in term_keys:
            score += 4.0
        elif any(name.startswith(term) for term in term_keys if len(term) >= 3):
            score += 2.0
        score += 0.3 if row["kind"] == "class" else 0.0
        symbols.append(
            {
                "name": row["name"],
                "qualified_name": row["qualified_name"],
                "kind": row["kind"],
                "path": row["path"],
                "start_line": row["start_line"],
                "end_line": row["end_line"],
                "signature": truncate_text(row["signature"] or row["name"], 240),
                "score": round(score, 3),
            }
        )
    symbols.sort(key=lambda item: item["score"], reverse=True)
    symbols = _diversify(symbols, max_per_path=3, limit=_clamp_limit(limit))
    return {
        **identity,
        "files": files,
        "symbols": symbols,
        "returned": len(files) + len(symbols),
    }


def search_memories(
    database: Database,
    query: str,
    root: str | Path | None = None,
    limit: int = 8,
    *,
    max_chars: int = _DEFAULT_MEMORY_CHARS,
    touch: bool = True,
) -> list[dict]:
    """Search saved memories and rank them for usefulness, not only BM25.

    Ranking combines FTS relevance, freshness, category importance, and how
    often a memory has been recalled before.  Results are trimmed so a long
    note cannot consume the whole context budget.
    """
    terms = query_terms(query)
    fts = fts_query(terms)
    if not terms or not fts:
        return []
    project = database.get_project(root) if root is not None else None
    fetch = min(50, max(1, int(limit)) * 4)
    select = """SELECT m.id,m.project_id,m.category,m.content,m.source,
                       m.importance,m.access_count,m.last_accessed_at,m.tags,
                       m.created_at,m.updated_at,p.name AS project,
                       p.root AS project_root,
                       bm25(memory_fts) AS rank,
                       MAX(0.0, 30.0 - (julianday('now') - julianday(m.updated_at)))
                           / 30.0 AS freshness,
                       MAX(0.0, julianday('now') - julianday(m.updated_at))
                           AS age_days
                FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                LEFT JOIN projects p ON p.id=m.project_id"""
    with database.connect() as connection:
        if project:
            rows = connection.execute(
                f"""{select}
                    WHERE memory_fts MATCH ? AND (m.project_id=? OR m.project_id IS NULL)
                    ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts, project["id"], fetch),
            ).fetchall()
        elif root is not None:
            # The caller named a project that is not registered. Only global
            # memories are safe to return; another checkout's notes stay private.
            rows = connection.execute(
                f"""{select}
                    WHERE memory_fts MATCH ? AND m.project_id IS NULL
                    ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts, fetch),
            ).fetchall()
        else:
            rows = connection.execute(
                f"""{select}
                    WHERE memory_fts MATCH ? ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts, fetch),
            ).fetchall()

    results: list[dict] = []
    for row in rows:
        importance = float(row["importance"] or 0.5)
        freshness = float(row["freshness"] or 0.0)
        access = min(int(row["access_count"] or 0), 10)
        score = (
            -float(row["rank"])
            + freshness * 1.5
            + importance * 2.0
            + category_boost(row["category"])
            + access * 0.05
        )
        content = row["content"]
        trimmed = truncate_text(content, max_chars)
        results.append(
            {
                "id": row["id"],
                "project_id": row["project_id"],
                "category": row["category"],
                "content": trimmed,
                "content_truncated": len(trimmed) < len(content),
                "source": row["source"],
                "importance": round(importance, 3),
                "tags": _decode_tags(row["tags"]),
                "access_count": int(row["access_count"] or 0),
                "last_accessed_at": row["last_accessed_at"],
                "age_days": round(float(row["age_days"] or 0.0), 1),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "project": row["project"],
                "project_root": row["project_root"],
                "score": round(score, 3),
            }
        )
    results.sort(key=lambda item: item["score"], reverse=True)
    results = results[: _clamp_limit(limit)]
    if touch:
        database.touch_memories([item["id"] for item in results])
    return results


def _clean_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        value = str(tag).strip()[:40]
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            cleaned.append(value)
        if len(cleaned) >= 12:
            break
    return cleaned


def _near_duplicate(existing: str, incoming: str) -> bool:
    left = " ".join(existing.split()).casefold()
    right = " ".join(incoming.split()).casefold()
    if left == right:
        return True
    if not left or not right:
        return False
    length_ratio = len(right) / len(left)
    if not 0.75 <= length_ratio <= 1.35:
        return False
    return jaccard(token_set(existing), token_set(incoming)) >= 0.92


def remember(
    database: Database,
    content: str,
    *,
    root: str | Path | None = None,
    category: str = "note",
    source: str = "agent",
    tags: list[str] | None = None,
    importance: float | None = None,
) -> dict:
    """Save a durable memory, merging near-duplicates instead of repeating them.

    Exact and near-duplicate detection keeps the memory store small, which is
    both a quality and a token-efficiency feature: the same fact is not
    retrieved, embedded, or paid for twice.
    """
    value = content.strip()
    if not value:
        raise ValueError("Memory content cannot be empty.")
    if len(value) > _MAX_MEMORY_CHARS:
        raise ValueError(
            f"Memory content is limited to {_MAX_MEMORY_CHARS:,} characters."
        )
    category_value = normalize_category(category)
    tag_values = _clean_tags(tags)
    importance_value = (
        category_importance(category_value)
        if importance is None
        else max(0.0, min(1.0, float(importance)))
    )
    project = database.get_project(root) if root is not None else None
    if root is not None and not project:
        project = database.register_project(root)
    project_id = project["id"] if project else None

    with database.connect() as connection:
        candidates = connection.execute(
            """SELECT id, content, category, importance, tags FROM memories
               WHERE project_id IS ? ORDER BY updated_at DESC LIMIT 200""",
            (project_id,),
        ).fetchall()
        existing = next(
            (row for row in candidates if _near_duplicate(row["content"], value)),
            None,
        )
        if existing:
            memory_id = existing["id"]
            existing_category = existing["category"]
            # A restatement should not downgrade a durable decision to a
            # progress note. Keep the more durable category; an equally
            # durable new label (decision -> architecture) still applies.
            merged_category = (
                category_value
                if category_importance(category_value)
                >= category_importance(existing_category)
                else existing_category
            )
            merged_tags = _clean_tags(
                [*_decode_tags(existing["tags"]), *tag_values]
            )
            connection.execute(
                """UPDATE memories
                   SET content=?, category=?, source=?, importance=?,
                       tags=?, updated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (
                    value,
                    merged_category,
                    source,
                    max(float(existing["importance"] or 0.0), importance_value),
                    json.dumps(merged_tags, ensure_ascii=False),
                    memory_id,
                ),
            )
            connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (memory_id,))
            connection.execute(
                "INSERT INTO memory_fts(rowid,content,category) VALUES(?,?,?)",
                (memory_id, value, merged_category),
            )
            merged = True
        else:
            cursor = connection.execute(
                """INSERT INTO memories(
                       project_id,category,content,source,importance,tags)
                   VALUES(?,?,?,?,?,?)""",
                (
                    project_id,
                    category_value,
                    value,
                    source,
                    importance_value,
                    json.dumps(tag_values, ensure_ascii=False),
                ),
            )
            memory_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO memory_fts(rowid,content,category) VALUES(?,?,?)",
                (memory_id, value, category_value),
            )
            merged = False
        row = connection.execute(
            """SELECT m.id,m.project_id,m.category,m.content,m.source,m.importance,
                      m.access_count,m.tags,m.created_at,m.updated_at,
                      p.name AS project,p.root AS project_root
               FROM memories m LEFT JOIN projects p ON p.id=m.project_id
               WHERE m.id=?""",
            (memory_id,),
        ).fetchone()
        result = dict(row)
        result["tags"] = _decode_tags(result.get("tags"))
        result["deduplicated"] = bool(existing)
        result["merged"] = merged
        connection.execute(
            """INSERT INTO project_events(project_id, kind, summary, detail)
               VALUES(?,?,?,?)""",
            (
                project_id,
                "memory.updated" if existing else "memory.saved",
                f"{'Updated' if existing else 'Saved'} {result['category']} memory #{memory_id}",
                json.dumps({"memory_id": memory_id, "category": result["category"]}),
            ),
        )
        return result


def update_memory(
    database: Database,
    memory_id: int,
    content: str,
    *,
    root: str | Path | None = None,
    category: str | None = None,
    global_scope: bool = False,
    tags: list[str] | None = None,
    importance: float | None = None,
) -> dict:
    row = database.get_memory(memory_id)
    if row is None:
        raise ValueError(f"Memory {memory_id} does not exist.")
    if global_scope:
        if row["project_id"] is not None:
            raise ValueError("Memory is project-scoped, not global.")
    elif root is not None:
        project = database.get_project(root)
        if project is None:
            raise ValueError(f"Project is not registered: {root}")
        if row["project_id"] is None:
            raise ValueError("Memory is global; use global_scope=true to update it.")
        if row["project_id"] != project["id"]:
            raise ValueError("Memory belongs to another project.")
    else:
        raise ValueError("Provide a project root or global_scope=true.")
    value = content.strip()
    if not value:
        raise ValueError("Memory content cannot be empty.")
    if len(value) > _MAX_MEMORY_CHARS:
        raise ValueError(
            f"Memory content is limited to {_MAX_MEMORY_CHARS:,} characters."
        )
    # A correction should not silently reclassify the memory. Only normalize and
    # replace the category when the caller explicitly supplied a new one.
    category_value = normalize_category(category) if category is not None else row["category"]
    updated = database.update_memory(
        memory_id,
        content=value,
        category=category_value,
        importance=importance,
        tags=_clean_tags(tags) if tags is not None else None,
    )
    if updated is None:  # pragma: no cover - guarded by get_memory above
        raise ValueError(f"Memory {memory_id} does not exist.")
    updated["tags"] = _decode_tags(updated.get("tags"))
    database.record_event(
        row["project_id"],
        "memory.updated",
        f"Updated {category_value} memory #{memory_id}",
        {"memory_id": memory_id, "category": category_value},
    )
    return updated


def forget_memory(
    database: Database,
    memory_id: int,
    *,
    root: str | Path | None = None,
    global_only: bool = False,
) -> dict:
    if root is None and not global_only:
        raise ValueError("Provide a project root or global_only=true.")
    row = database.get_memory(memory_id)
    if row is None:
        raise ValueError(f"Memory {memory_id} does not exist.")
    if global_only and row["project_id"] is not None:
        raise ValueError("Memory is project-scoped, not global.")
    if root is not None and row["project_id"] is not None:
        project = database.get_project(root)
        if project is None:
            raise ValueError(
                "Project is not registered; only global memories can be deleted."
            )
        if row["project_id"] != project["id"]:
            raise ValueError("Memory belongs to another project.")
    if not global_only and root is not None and row["project_id"] is None:
        raise ValueError("Memory is global; use global_only=true to delete it.")
    if not database.delete_memory(memory_id):
        raise ValueError(f"Memory {memory_id} does not exist.")
    database.record_event(
        row["project_id"],
        "memory.deleted",
        f"Deleted {row['category']} memory #{memory_id}",
        {"memory_id": memory_id, "category": row["category"]},
    )
    return {"id": memory_id, "deleted": True}


def prune_memories(
    database: Database,
    *,
    root: str | Path | None = None,
    older_than_days: int = 90,
    categories: list[str] | None = None,
    include_global: bool = False,
    dry_run: bool = True,
) -> dict:
    """Remove stale low-value memories without touching durable decisions.

    The default is a dry run.  Callers must opt in to deletion, and decisions,
    pitfalls, discoveries, and conventions are never selected by default.
    """
    days = max(1, int(older_than_days))
    selected = [normalize_category(item) for item in (categories or ["progress", "note"])]
    project = database.get_project(root) if root is not None else None
    if root is not None and project is None:
        raise ValueError(
            f"Project is not registered: {root}. Run 'amom init' or point --root at a checkout."
        )
    placeholders = ",".join("?" for _ in selected)
    clauses = [f"category IN ({placeholders})"]
    params: list[object] = list(selected)
    clauses.append("updated_at < datetime('now', ?)")
    params.append(f"-{days} days")
    if root is not None and project is not None:
        if include_global:
            clauses.append("(project_id = ? OR project_id IS NULL)")
            params.append(project["id"])
        else:
            clauses.append("project_id = ?")
            params.append(project["id"])
    else:
        clauses.append("project_id IS NULL")
    where = " AND ".join(clauses)
    with database.connect() as connection:
        rows = connection.execute(
            f"SELECT id FROM memories WHERE {where} ORDER BY updated_at", params
        ).fetchall()
        ids = [int(row["id"]) for row in rows]
        if not dry_run and ids:
            placeholders = ",".join("?" for _ in ids)
            connection.execute(
                f"DELETE FROM memory_fts WHERE rowid IN ({placeholders})", ids
            )
            connection.execute(f"DELETE FROM memories WHERE id IN ({placeholders})", ids)
    return {
        "matched": len(ids),
        "deleted": 0 if dry_run else len(ids),
        "dry_run": dry_run,
        "older_than_days": days,
        "categories": selected,
        "ids": ids[:50],
    }


def get_context(
    database: Database,
    root: str | Path,
    query: str,
    *,
    max_tokens: int = 2_000,
    limit: int = 8,
    include_content: bool = False,
    max_chars: int = _DEFAULT_SNIPPET_CHARS,
    max_lines: int = _DEFAULT_SNIPPET_LINES,
) -> dict:
    """Build a compact, budgeted context pack for an agent task."""
    project = database.get_project(root)
    if not project:
        raise ValueError(f"Project is not registered. Run 'amom init' in: {root}")
    results = search_code(
        database,
        root,
        query,
        limit,
        include_content=include_content,
        max_chars=max_chars,
        max_lines=max_lines,
    )
    memories = search_memories(
        database,
        query,
        root,
        limit=limit,
        max_chars=min(_DEFAULT_MEMORY_CHARS, max_chars),
    )
    structure = structure_from_index(database, project["id"])
    summary = structure_summary(structure)
    recent_events = database.list_events(project["id"], limit=4)

    matched_paths = {row["path"] for row in results["files"]}
    matched_paths.update(row["path"] for row in results["symbols"])
    relevant_edges: list[dict] = []
    if matched_paths:
        placeholders = ",".join("?" for _ in matched_paths)
        with database.connect() as connection:
            rows = connection.execute(
                f"""SELECT source.path AS source, target.path AS target, r.source_line
                    FROM relations r JOIN files source ON source.id=r.source_file_id
                    JOIN files target ON target.id=r.target_file_id
                    WHERE r.project_id=? AND (source.path IN ({placeholders}) OR target.path IN ({placeholders}))
                    ORDER BY source.path, r.source_line LIMIT 20""",
                (project["id"], *matched_paths, *matched_paths),
            ).fetchall()
            relevant_edges = [dict(row) for row in rows]

    pack = {
        "project": project["name"],
        "project_root": project["root"],
        "project_id": project["id"],
        "query": query,
        "structure": summary,
        "files": results["files"],
        "symbols": results["symbols"],
        "memories": memories,
        "dependencies": relevant_edges,
        "recent_events": [
            {
                "kind": event["kind"],
                "summary": event["summary"],
                "created_at": event["created_at"],
            }
            for event in recent_events
        ],
        "hint": (
            "Open only the cited line ranges. Call memory_get_context with a "
            "narrower query instead of re-reading whole files."
        ),
        "limits": {
            "max_tokens": max_tokens,
            "snippet_chars": max_chars,
            "note": "Token count is an estimate; keep source reads bounded.",
        },
    }
    budget_chars = max(128, max(1, max_tokens) * 4)
    was_truncated = False

    def item_size(value: object) -> int:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    def remaining_paths() -> set[str]:
        paths = {row["path"] for row in pack["files"]}
        paths.update(row["path"] for row in pack["symbols"])
        return paths

    def prune_dependencies() -> bool:
        if not pack["dependencies"]:
            return False
        paths = remaining_paths()
        kept = [
            edge
            for edge in pack["dependencies"]
            if edge["source"] in paths and edge["target"] in paths
        ]
        changed = len(kept) != len(pack["dependencies"])
        pack["dependencies"] = kept
        return changed

    def serialized_size() -> int:
        return len(json.dumps(pack, ensure_ascii=False, separators=(",", ":")))

    while serialized_size() > budget_chars:
        if prune_dependencies():
            was_truncated = True
            continue
        candidates = [
            (item_size(pack[key][-1]), index, key)
            for index, key in enumerate(
                ("files", "memories", "symbols", "dependencies", "recent_events")
            )
            if pack[key]
        ]
        if not candidates:
            break
        _, _, key = max(candidates)
        pack[key].pop()
        was_truncated = True

    if prune_dependencies():
        was_truncated = True
    pack["limits"]["estimated_chars"] = serialized_size()
    pack["limits"]["estimated_tokens"] = math.ceil(
        pack["limits"]["estimated_chars"] / 4
    )
    pack["limits"]["truncated"] = was_truncated or serialized_size() > budget_chars
    return pack
