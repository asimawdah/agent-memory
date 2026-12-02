"""Evidence-backed search and compact context-pack construction."""

from __future__ import annotations

import math
import re
from pathlib import Path

from .database import Database

_WORDS = re.compile(r"[\w./-]{2,}", re.UNICODE)


def _fts_query(query: str) -> str:
    terms = list(dict.fromkeys(_WORDS.findall(query)))[:12]
    return " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)


def search_code(database: Database, root: str | Path, query: str, limit: int = 8) -> dict:
    project = database.get_project(root)
    if not project:
        return {"project": str(Path(root).resolve()), "files": [], "symbols": []}
    fts_query = _fts_query(query)
    if not fts_query:
        return {"project": project["name"], "files": [], "symbols": []}
    with database.connect() as connection:
        chunk_rows = connection.execute(
            """SELECT f.path, f.language, c.start_line, c.end_line, c.content,
                      bm25(chunk_fts) AS rank
               FROM chunk_fts JOIN chunks c ON c.id=chunk_fts.rowid
               JOIN files f ON f.id=c.file_id
               WHERE chunk_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts_query, project["id"], max(1, min(limit, 50))),
        ).fetchall()
        symbol_rows = connection.execute(
            """SELECT s.name, s.qualified_name, s.kind, f.path, s.start_line, s.end_line,
                      s.signature, bm25(symbol_fts) AS rank
               FROM symbol_fts JOIN symbols s ON s.id=symbol_fts.rowid
               JOIN files f ON f.id=s.file_id
               WHERE symbol_fts MATCH ? AND f.project_id=?
               ORDER BY rank LIMIT ?""",
            (fts_query, project["id"], max(1, min(limit, 50))),
        ).fetchall()
    return {
        "project": project["name"],
        "files": [dict(row) for row in chunk_rows],
        "symbols": [dict(row) for row in symbol_rows],
    }


def search_memories(
    database: Database, query: str, root: str | Path | None = None, limit: int = 8
) -> list[dict]:
    fts_query = _fts_query(query)
    if not fts_query:
        return []
    project = database.get_project(root) if root else None
    with database.connect() as connection:
        if project:
            rows = connection.execute(
                """SELECT m.id,m.category,m.content,m.source,m.created_at,m.updated_at,p.name AS project
                   FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                   LEFT JOIN projects p ON p.id=m.project_id
                   WHERE memory_fts MATCH ? AND (m.project_id=? OR m.project_id IS NULL)
                   ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts_query, project["id"], max(1, min(limit, 50))),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT m.id,m.category,m.content,m.source,m.created_at,m.updated_at,p.name AS project
                   FROM memory_fts JOIN memories m ON m.id=memory_fts.rowid
                   LEFT JOIN projects p ON p.id=m.project_id
                   WHERE memory_fts MATCH ? ORDER BY bm25(memory_fts) LIMIT ?""",
                (fts_query, max(1, min(limit, 50))),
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
    if len(value) > 20_000:
        raise ValueError("Memory content is limited to 20,000 characters.")
    project = database.get_project(root) if root else None
    if root and not project:
        project = database.register_project(root)
    with database.connect() as connection:
        cursor = connection.execute(
            "INSERT INTO memories(project_id,category,content,source) VALUES(?,?,?,?)",
            (project["id"] if project else None, category.strip() or "note", value, source),
        )
        memory_id = cursor.lastrowid
        connection.execute(
            "INSERT INTO memory_fts(rowid,content,category) VALUES(?,?,?)",
            (memory_id, value, category.strip() or "note"),
        )
        row = connection.execute(
            "SELECT id,category,content,source,created_at FROM memories WHERE id=?", (memory_id,)
        ).fetchone()
    return dict(row)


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
        "query": query,
        "files": results["files"],
        "symbols": results["symbols"],
        "memories": memories,
        "dependencies": relevant_edges,
        "limits": {"max_tokens": max_tokens, "note": "Token count is an estimate; keep source reads bounded."},
    }
    budget_chars = max(128, max(1, max_tokens) * 4)
    was_truncated = False

    def serialized_size() -> int:
        import json

        return len(json.dumps(pack, ensure_ascii=False, separators=(",", ":")))

    while serialized_size() > budget_chars and (pack["files"] or pack["memories"] or pack["symbols"]):
        candidates = [
            (len(pack[key][-1].get("content", pack[key][-1].get("signature", ""))), key)
            for key in ("files", "memories", "symbols")
            if pack[key]
        ]
        if not candidates:
            break
        _, key = max(candidates)
        pack[key].pop()
        was_truncated = True

    pack["limits"]["estimated_chars"] = serialized_size()
    pack["limits"]["estimated_tokens"] = math.ceil(pack["limits"]["estimated_chars"] / 4)
    pack["limits"]["truncated"] = was_truncated or serialized_size() > budget_chars
    return pack
