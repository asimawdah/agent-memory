"""Evidence-backed search and compact context-pack construction."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .database import Database

_WORDS = re.compile(r"[\w./-]+", re.UNICODE)
_MAX_MEMORY_CHARS = 20_000
_MAX_QUERY_CHARS = 2_000


def _fts_query(query: str) -> str:
    terms = [
        term
        for term in dict.fromkeys(_WORDS.findall(query[:_MAX_QUERY_CHARS]))
        if re.search(r"\w", term)
    ][:12]
    return " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)


def _clamp_limit(limit: int) -> int:
    return max(1, min(int(limit), 50))


def search_code(database: Database, root: str | Path, query: str, limit: int = 8) -> dict:
    project = database.get_project(root)
    if not project:
        return {
            "project": str(Path(root).resolve()),
            "project_root": str(Path(root).resolve()),
            "project_id": None,
            "files": [],
            "symbols": [],
        }
    identity = {
        "project": project["name"],
        "project_root": project["root"],
        "project_id": project["id"],
    }
    fts_query = _fts_query(query)
    if not fts_query:
        return {**identity, "files": [], "symbols": []}
    with database.connect() as connection:
        chunk_rows = connection.execute(
            """SELECT f.path, f.language, c.start_line, c.end_line, c.content,
                      bm25(chunk_fts) AS rank
               FROM chunk_fts JOIN chunks c ON c.id=chunk_fts.rowid
               JOIN files f ON f.id=c.file_id
               WHERE chunk_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts_query, project["id"], _clamp_limit(limit)),
        ).fetchall()
        symbol_rows = connection.execute(
            """SELECT s.name, s.qualified_name, s.kind, f.path, s.start_line, s.end_line,
                      s.signature, bm25(symbol_fts) AS rank
               FROM symbol_fts JOIN symbols s ON s.id=symbol_fts.rowid
               JOIN files f ON f.id=s.file_id
               WHERE symbol_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts_query, project["id"], _clamp_limit(limit)),
        ).fetchall()
    return {
        **identity,
        "files": [dict(row) for row in chunk_rows],
        "symbols": [dict(row) for row in symbol_rows],
    }


def search_memories(
    database: Database, query: str, root: str | Path | None = None, limit: int = 8
) -> list[dict]:
    fts_query = _fts_query(query)
    if not fts_query:
        return []
    project = database.get_project(root) if root is not None else None
    with database.connect() as connection:
        if project:
            rows = connection.execute(
                """SELECT m.id,m.category,m.content,m.source,m.created_at,m.updated_at,
                          p.name AS project, p.root AS project_root, m.project_id
                   FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                   LEFT JOIN projects p ON p.id=m.project_id
                   WHERE memory_fts MATCH ? AND (m.project_id=? OR m.project_id IS NULL)
                   ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts_query, project["id"], _clamp_limit(limit)),
            ).fetchall()
        elif root is not None:
            # The caller asked for a specific project that is not registered.
            # Only global memories are safe to return; returning every project
            # would leak another checkout's notes into this one.
            rows = connection.execute(
                """SELECT m.id,m.category,m.content,m.source,m.created_at,m.updated_at,
                          p.name AS project, p.root AS project_root, m.project_id
                   FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                   LEFT JOIN projects p ON p.id=m.project_id
                   WHERE memory_fts MATCH ? AND m.project_id IS NULL
                   ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts_query, _clamp_limit(limit)),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT m.id,m.category,m.content,m.source,m.created_at,m.updated_at,
                          p.name AS project, p.root AS project_root, m.project_id
                   FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                   LEFT JOIN projects p ON p.id=m.project_id
                   WHERE memory_fts MATCH ? ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts_query, _clamp_limit(limit)),
            ).fetchall()
    return [dict(row) for row in rows]


def remember(
    database: Database,
    content: str,
    *,
    root: str | Path | None = None,
    category: str = "note",
    source: str = "agent",
) -> dict:
    value = content.strip()
    if not value:
        raise ValueError("Memory content cannot be empty.")
    if len(value) > _MAX_MEMORY_CHARS:
        raise ValueError(
            f"Memory content is limited to {_MAX_MEMORY_CHARS:,} characters."
        )
    category_value = (category.strip() or "note")[:64]
    project = database.get_project(root) if root is not None else None
    if root is not None and not project:
        project = database.register_project(root)
    project_id = project["id"] if project else None
    with database.connect() as connection:
        existing = connection.execute(
            """SELECT id FROM memories
               WHERE project_id IS ? AND content = ?
               ORDER BY id LIMIT 1""",
            (project_id, value),
        ).fetchone()
        if existing:
            memory_id = existing["id"]
            connection.execute(
                """UPDATE memories
                   SET category = ?, source = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (category_value, source, memory_id),
            )
            connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (memory_id,))
            connection.execute(
                "INSERT INTO memory_fts(rowid,content,category) VALUES(?,?,?)",
                (memory_id, value, category_value),
            )
        else:
            cursor = connection.execute(
                "INSERT INTO memories(project_id,category,content,source) VALUES(?,?,?,?)",
                (project_id, category_value, value, source),
            )
            memory_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO memory_fts(rowid,content,category) VALUES(?,?,?)",
                (memory_id, value, category_value),
            )
        row = connection.execute(
            """SELECT m.id,m.project_id,m.category,m.content,m.source,m.created_at,
                      m.updated_at,p.name AS project,p.root AS project_root
               FROM memories m LEFT JOIN projects p ON p.id=m.project_id
               WHERE m.id=?""",
            (memory_id,),
        ).fetchone()
        result = dict(row)
        result["deduplicated"] = bool(existing)
        return result


def update_memory(
    database: Database,
    memory_id: int,
    content: str,
    *,
    root: str | Path | None = None,
    category: str = "note",
    global_scope: bool = False,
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
    updated = database.update_memory(
        memory_id,
        content=value,
        category=(category.strip() or "note")[:64],
    )
    if updated is None:  # pragma: no cover - guarded by get_memory above
        raise ValueError(f"Memory {memory_id} does not exist.")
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
    return {"id": memory_id, "deleted": True}


def get_context(
    database: Database,
    root: str | Path,
    query: str,
    *,
    max_tokens: int = 2_000,
    limit: int = 8,
) -> dict:
    project = database.get_project(root)
    if not project:
        raise ValueError(f"Project is not registered. Run 'agent-memory init' in: {root}")
    results = search_code(database, root, query, limit)
    memories = search_memories(database, query, root, limit=limit)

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
        "files": results["files"],
        "symbols": results["symbols"],
        "memories": memories,
        "dependencies": relevant_edges,
        "limits": {
            "max_tokens": max_tokens,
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
        """Drop edges whose endpoint is no longer present in the pack."""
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
        # A removed file or symbol invalidates its dependency edges. Prune them
        # before dropping more useful content, otherwise one oversized item can
        # silently cost several related edges.
        if prune_dependencies():
            was_truncated = True
            continue
        candidates = [
            (item_size(pack[key][-1]), index, key)
            for index, key in enumerate(("files", "memories", "symbols", "dependencies"))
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
