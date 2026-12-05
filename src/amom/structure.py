"""Compact project structure snapshots and change history.

Agents need the shape of a project before they need its contents.  A structure
snapshot answers "what is here?" in a few hundred tokens: languages, top-level
directories, entry points, and a bounded file tree.  Snapshots are stored so a
fresh session does not have to walk the filesystem again, and they are only
rewritten when the structure actually changes.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from .database import Database, prune_project_history

_ENTRY_NAMES = {
    "readme.md",
    "readme.rst",
    "readme.txt",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "package.json",
    "pnpm-workspace.yaml",
    "cargo.toml",
    "go.mod",
    "pubspec.yaml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "composer.json",
    "gemfile",
    "mix.exs",
    "makefile",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "justfile",
    "procfile",
}

_ENTRY_BASENAMES = {
    "main.py",
    "app.py",
    "manage.py",
    "wsgi.py",
    "asgi.py",
    "index.ts",
    "index.js",
    "main.ts",
    "main.js",
    "main.go",
    "main.rs",
    "lib.rs",
    "main.dart",
    "main.kt",
    "main.java",
    "main.swift",
}

_MAX_SNAPSHOTS = 20
_MAX_TREE_ENTRIES = 2_000


def _entry_points(paths: list[str]) -> list[str]:
    found: list[str] = []
    for path in paths:
        name = Path(path).name.casefold()
        if name in _ENTRY_NAMES or name in _ENTRY_BASENAMES:
            found.append(path)
        elif path.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")):
            found.append(path)
    # Prefer root-level manifests and then code entry points, both deterministic.
    return sorted(dict.fromkeys(found), key=lambda item: (item.count("/"), item))[:12]


def _language_summary(rows: list[dict]) -> dict:
    summary: dict[str, dict[str, int]] = defaultdict(
        lambda: {"files": 0, "lines": 0, "bytes": 0, "symbols": 0}
    )
    for row in rows:
        bucket = summary[row["language"]]
        bucket["files"] += 1
        bucket["lines"] += int(row.get("line_count") or 0)
        bucket["bytes"] += int(row.get("size") or 0)
        bucket["symbols"] += int(row.get("symbols") or 0)
    return dict(sorted(summary.items(), key=lambda item: (-item[1]["files"], item[0])))


def _directory_summary(rows: list[dict]) -> dict:
    summary: dict[str, dict[str, int]] = defaultdict(
        lambda: {"files": 0, "lines": 0, "symbols": 0}
    )
    for row in rows:
        parts = Path(row["path"]).parts
        for depth in (1, 2):
            if len(parts) <= depth:
                continue
            directory = "/".join(parts[:depth])
            bucket = summary[directory]
            bucket["files"] += 1
            bucket["lines"] += int(row.get("line_count") or 0)
            bucket["symbols"] += int(row.get("symbols") or 0)
    return dict(sorted(summary.items(), key=lambda item: (-item[1]["files"], item[0])))


def _tree(rows: list[dict], max_entries: int) -> list[str]:
    max_entries = max(1, min(int(max_entries), _MAX_TREE_ENTRIES))
    lines = []
    for row in rows[: max(1, max_entries)]:
        details = [row["language"]]
        if row.get("line_count"):
            details.append(f"{row['line_count']} lines")
        if row.get("symbols"):
            details.append(f"{row['symbols']} symbols")
        lines.append(f"{row['path']} ({', '.join(details)})")
    if len(rows) > max_entries:
        lines.append(f"… {len(rows) - max_entries} more files")
    return lines


def build_structure(
    database: Database,
    project_id: int,
    *,
    max_tree_entries: int = 200,
) -> dict:
    """Build a compact, deterministic description of the indexed project."""
    with database.connect() as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                """SELECT f.path, f.language, f.size, f.line_count,
                          (SELECT COUNT(*) FROM symbols s WHERE s.file_id = f.id)
                              AS symbols
                   FROM files f WHERE f.project_id = ?
                   ORDER BY f.path""",
                (project_id,),
            )
        ]
        kind_rows = connection.execute(
            """SELECT s.kind, COUNT(*) AS count
               FROM symbols s JOIN files f ON f.id = s.file_id
               WHERE f.project_id=? GROUP BY s.kind ORDER BY count DESC""",
            (project_id,),
        ).fetchall()

    paths = [row["path"] for row in rows]
    total_bytes = sum(int(row.get("size") or 0) for row in rows)
    total_lines = sum(int(row.get("line_count") or 0) for row in rows)
    symbol_count = sum(int(row.get("symbols") or 0) for row in rows)
    digest_source = json.dumps(
        [
            [row["path"], row["language"], row.get("size"), row.get("line_count"),
             row.get("symbols")]
            for row in rows
        ],
        separators=(",", ":"),
    )
    structure_hash = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:32]
    return {
        "structure_hash": structure_hash,
        "file_count": len(rows),
        "symbol_count": symbol_count,
        "total_bytes": total_bytes,
        "total_lines": total_lines,
        "languages": _language_summary(rows),
        "directories": _directory_summary(rows),
        "entry_points": _entry_points(paths),
        "symbol_kinds": {row["kind"]: row["count"] for row in kind_rows},
        "tree": _tree(rows, max_tree_entries),
    }


def save_structure(
    database: Database,
    project_id: int,
    *,
    structure: dict | None = None,
    force: bool = False,
    max_tree_entries: int = 200,
) -> dict | None:
    """Persist a snapshot when the structure hash changed.

    Returns the saved snapshot, or ``None`` when nothing changed and ``force``
    is false.  Older snapshots are pruned so long-lived projects do not grow an
    unbounded history table.
    """
    value = structure or build_structure(
        database, project_id, max_tree_entries=max_tree_entries
    )
    with database.connect() as connection:
        latest = connection.execute(
            """SELECT structure_hash FROM project_snapshots
               WHERE project_id=? ORDER BY id DESC LIMIT 1""",
            (project_id,),
        ).fetchone()
        if latest and latest["structure_hash"] == value["structure_hash"] and not force:
            return None
        cursor = connection.execute(
            """INSERT INTO project_snapshots(
                   project_id, structure_hash, file_count, symbol_count,
                   total_bytes, total_lines, languages, directories,
                   entry_points, tree, symbol_kinds)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                project_id,
                value["structure_hash"],
                value["file_count"],
                value["symbol_count"],
                value["total_bytes"],
                value["total_lines"],
                json.dumps(value["languages"], ensure_ascii=False),
                json.dumps(value["directories"], ensure_ascii=False),
                json.dumps(value["entry_points"], ensure_ascii=False),
                json.dumps(value["tree"], ensure_ascii=False),
                json.dumps(value["symbol_kinds"], ensure_ascii=False),
            ),
        )
        snapshot_id = int(cursor.lastrowid or 0)
        connection.execute(
            """DELETE FROM project_snapshots
               WHERE project_id=? AND id NOT IN (
                   SELECT id FROM project_snapshots
                   WHERE project_id=? ORDER BY id DESC LIMIT ?
               )""",
            (project_id, project_id, _MAX_SNAPSHOTS),
        )
        connection.execute(
            """INSERT INTO project_events(project_id, kind, summary, detail)
               VALUES(?, 'structure.saved', ?, ?)""",
            (
                project_id,
                f"Saved structure snapshot: {value['file_count']} files, "
                f"{value['symbol_count']} symbols",
                json.dumps({"snapshot_id": snapshot_id}, ensure_ascii=False),
            ),
        )
        prune_project_history(connection, project_id)
    return {**value, "id": snapshot_id}


def _decode_snapshot(row: dict) -> dict:
    value = dict(row)
    for key in ("languages", "directories", "entry_points", "tree", "symbol_kinds"):
        raw = value.get(key)
        if isinstance(raw, str):
            try:
                value[key] = json.loads(raw)
            except json.JSONDecodeError:
                value[key] = {} if key not in {"entry_points", "tree"} else []
    return value


def get_structure(database: Database, project_id: int) -> dict | None:
    """Return the latest saved snapshot, if one exists."""
    with database.connect() as connection:
        row = connection.execute(
            """SELECT * FROM project_snapshots
               WHERE project_id=? ORDER BY id DESC LIMIT 1""",
            (project_id,),
        ).fetchone()
    return _decode_snapshot(dict(row)) if row else None


def structure_summary(structure: dict | None, *, limit: int = 6) -> dict | None:
    """Trim a snapshot to the part worth spending tokens on at task start."""
    if not structure:
        return None
    languages = list(structure.get("languages", {}).items())[:limit]
    directories = list(structure.get("directories", {}).items())[:limit]
    return {
        "file_count": structure.get("file_count", 0),
        "symbol_count": structure.get("symbol_count", 0),
        "total_lines": structure.get("total_lines", 0),
        "languages": {
            name: {"files": data["files"], "lines": data["lines"]}
            for name, data in languages
        },
        "directories": {
            name: {"files": data["files"], "symbols": data["symbols"]}
            for name, data in directories
        },
        "entry_points": structure.get("entry_points", [])[:8],
        "symbol_kinds": dict(list(structure.get("symbol_kinds", {}).items())[:6]),
        "structure_hash": structure.get("structure_hash"),
        "snapshot_at": structure.get("created_at"),
    }


def structure_from_index(
    database: Database,
    project_id: int,
    *,
    max_tree_entries: int = 200,
) -> dict:
    """Return the latest snapshot, building one if the project has none."""
    snapshot = get_structure(database, project_id)
    if snapshot is not None:
        return snapshot
    value = build_structure(database, project_id, max_tree_entries=max_tree_entries)
    return {**value, "created_at": None}
