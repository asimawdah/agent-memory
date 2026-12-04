"""SQLite persistence shared by all local agent integrations."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .config import allow_unsafe_root, database_path, is_unsafe_project_root

SCHEMA_VERSION = 2


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(database_path(path)).expanduser().resolve()
        self._prepare_path()
        self.initialize()

    def _prepare_path(self) -> None:
        parent = self.path.parent
        existed = parent.exists()
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "nt":
            return
        try:
            if not existed:
                parent.chmod(0o700)
            if self.path.exists():
                self.path.chmod(0o600)
        except OSError:
            # Permissions are best effort on filesystems that do not support
            # POSIX modes (some network mounts). The database is still local.
            pass

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            had_schema = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='projects'"
            ).fetchone()
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            self._create_schema(connection)
            if had_schema:
                # Databases created before schema versioning (user_version=0)
                # already contain the baseline tables but may lack new columns.
                self._ensure_column(connection, "projects", "last_used_at", "TEXT")
                if version == 0:
                    row = connection.execute(
                        "SELECT value FROM metadata WHERE key='schema_version'"
                    ).fetchone()
                    version = int(row[0]) if row and str(row[0]).isdigit() else 1
                version = self._migrate(connection, version)
            else:
                version = SCHEMA_VERSION
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute(
                "INSERT OR REPLACE INTO metadata(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            connection.execute(
                "INSERT OR REPLACE INTO metadata(key, value) VALUES('schema_applied', ?)",
                (str(version),),
            )
        if os.name != "nt":
            try:
                self.path.chmod(0o600)
            except OSError:
                pass

    def _migrate(self, connection: sqlite3.Connection, version: int) -> int:
        while version < SCHEMA_VERSION:
            if version == 1:
                self._ensure_column(connection, "projects", "last_used_at", "TEXT")
                version = 2
            else:  # pragma: no cover - protects against future unhandled schemas
                break
        return version

    @staticmethod
    def _ensure_column(
        connection: sqlite3.Connection, table: str, column: str, definition: str
    ) -> None:
        columns = {
            row["name"] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if column in columns:
            return
        try:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        except sqlite3.OperationalError as exc:
            # Two MCP processes can migrate the same legacy database at the
            # same moment. The loser sees the column already added.
            if "duplicate column name" not in str(exc).lower():
                raise

    @staticmethod
    def _create_schema(connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY,
                root TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_used_at TEXT,
                indexed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                language TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(project_id, path)
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                start_line INTEGER NOT NULL,
                end_line INTEGER NOT NULL,
                content TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
                path,
                content,
                tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS symbols (
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                qualified_name TEXT NOT NULL,
                kind TEXT NOT NULL,
                start_line INTEGER NOT NULL,
                end_line INTEGER NOT NULL,
                signature TEXT NOT NULL DEFAULT ''
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS symbol_fts USING fts5(
                name UNINDEXED,
                qualified_name,
                signature,
                tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS imports (
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                import_path TEXT NOT NULL,
                line INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS relations (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                source_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                target_file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                source_line INTEGER NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.8,
                UNIQUE(source_file_id, target_file_id, kind, source_line)
            );
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY,
                project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
                category TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'agent',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                content,
                category,
                tokenize='unicode61'
            );
            CREATE INDEX IF NOT EXISTS idx_files_project ON files(project_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_id);
            CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_id);
            CREATE INDEX IF NOT EXISTS idx_imports_file ON imports(file_id);
            CREATE INDEX IF NOT EXISTS idx_memories_project ON memories(project_id);
            """
        )

    # ------------------------------------------------------------- projects

    @staticmethod
    def _validate_root(root: str | Path) -> Path:
        project_root = Path(root).expanduser().resolve()
        if not project_root.is_dir():
            raise NotADirectoryError(f"Project directory does not exist: {project_root}")
        if is_unsafe_project_root(project_root) and not allow_unsafe_root():
            raise ValueError(
                "Refusing to register a home directory or filesystem root as a "
                "project. Point --root at the project checkout. Set "
                "AMOM_ALLOW_UNSAFE_ROOT=1 only if this is intentional."
            )
        return project_root

    def register_project(self, root: str | Path, name: str | None = None) -> dict:
        """Register a project, preserving a custom name on later registrations.

        The write is a single UPSERT so concurrent tool calls and MCP processes
        registering the same checkout cannot race between SELECT and INSERT.
        """
        project_root = self._validate_root(root)
        explicit_name = (name or "").strip()
        project_name = explicit_name or project_root.name or "project"
        with self.connect() as connection:
            if explicit_name:
                connection.execute(
                    """INSERT INTO projects(root, name, last_used_at)
                       VALUES(?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(root) DO UPDATE SET
                           name = excluded.name,
                           updated_at = CURRENT_TIMESTAMP,
                           last_used_at = CURRENT_TIMESTAMP""",
                    (str(project_root), project_name),
                )
            else:
                connection.execute(
                    """INSERT INTO projects(root, name, last_used_at)
                       VALUES(?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(root) DO UPDATE SET
                           updated_at = CURRENT_TIMESTAMP,
                           last_used_at = CURRENT_TIMESTAMP""",
                    (str(project_root), project_name),
                )
            row = connection.execute(
                """SELECT id, root, name, created_at, updated_at, last_used_at, indexed_at
                   FROM projects WHERE root = ?""",
                (str(project_root),),
            ).fetchone()
            return dict(row)

    def touch_project(self, root: str | Path) -> None:
        project_root = Path(root).expanduser().resolve()
        with self.connect() as connection:
            connection.execute(
                """UPDATE projects
                   SET last_used_at = CURRENT_TIMESTAMP
                   WHERE root = ?""",
                (str(project_root),),
            )

    def get_project(self, root: str | Path) -> dict | None:
        project_root = Path(root).expanduser().resolve()
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE root = ?", (str(project_root),)
            ).fetchone()
            return dict(row) if row else None

    def list_projects(self) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT p.*,
                          (SELECT COUNT(*) FROM files f WHERE f.project_id = p.id)
                              AS file_count,
                          (SELECT COUNT(*) FROM memories m WHERE m.project_id = p.id)
                              AS memory_count
                   FROM projects p
                   ORDER BY COALESCE(p.last_used_at, p.updated_at) DESC,
                            p.name COLLATE NOCASE"""
            ).fetchall()
            return [dict(row) for row in rows]

    # -------------------------------------------------------------- memories

    def get_memory(self, memory_id: int) -> dict | None:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT m.*, p.name AS project, p.root AS project_root
                   FROM memories m
                   LEFT JOIN projects p ON p.id = m.project_id
                   WHERE m.id = ?""",
                (memory_id,),
            ).fetchone()
            return dict(row) if row else None

    def update_memory(
        self,
        memory_id: int,
        *,
        content: str,
        category: str,
    ) -> dict | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """UPDATE memories
                   SET content = ?, category = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (content, category, memory_id),
            )
            connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (memory_id,))
            connection.execute(
                "INSERT INTO memory_fts(rowid, content, category) VALUES(?,?,?)",
                (memory_id, content, category),
            )
            updated = connection.execute(
                "SELECT * FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            return dict(updated) if updated else None

    def delete_memory(self, memory_id: int) -> bool:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                return False
            connection.execute("DELETE FROM memory_fts WHERE rowid = ?", (memory_id,))
            connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return True

    def project_counts(self, project_id: int) -> dict:
        with self.connect() as connection:
            return {
                "files": connection.execute(
                    "SELECT COUNT(*) FROM files WHERE project_id=?", (project_id,)
                ).fetchone()[0],
                "symbols": connection.execute(
                    """SELECT COUNT(*) FROM symbols s
                       JOIN files f ON f.id = s.file_id
                       WHERE f.project_id = ?""",
                    (project_id,),
                ).fetchone()[0],
                "memories": connection.execute(
                    "SELECT COUNT(*) FROM memories WHERE project_id=?",
                    (project_id,),
                ).fetchone()[0],
                "global_memories": connection.execute(
                    "SELECT COUNT(*) FROM memories WHERE project_id IS NULL"
                ).fetchone()[0],
                "dependencies": connection.execute(
                    "SELECT COUNT(*) FROM relations WHERE project_id=?", (project_id,)
                ).fetchone()[0],
            }
