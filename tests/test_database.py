from __future__ import annotations

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from amom.database import SCHEMA_VERSION, Database


def test_new_database_uses_current_schema_version(database: Database):
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        row = connection.execute(
            "SELECT value FROM metadata WHERE key='schema_version'"
        ).fetchone()
        assert row["value"] == str(SCHEMA_VERSION)
        columns = {
            item["name"] for item in connection.execute("PRAGMA table_info(projects)")
        }
        assert "last_used_at" in columns


def test_legacy_database_is_migrated_without_data_loss(tmp_path: Path):
    path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO metadata(key, value) VALUES('schema_version', '1');
        CREATE TABLE projects (
            id INTEGER PRIMARY KEY,
            root TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            indexed_at TEXT
        );
        INSERT INTO projects(root, name) VALUES('/legacy/project', 'legacy');
        """
    )
    connection.commit()
    connection.close()

    database = Database(path)
    project = database.get_project(Path("/legacy/project"))
    assert project is not None
    assert project["name"] == "legacy"
    assert project["last_used_at"] is None
    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        metadata = connection.execute(
            "SELECT value FROM metadata WHERE key='schema_version'"
        ).fetchone()["value"]
        assert metadata == str(SCHEMA_VERSION)
        columns = {
            item["name"] for item in connection.execute("PRAGMA table_info(projects)")
        }
        assert "last_used_at" in columns


def test_project_delete_cascades_and_cleans_fts_indexes(
    database: Database, project_root: Path
):
    from amom.indexer import index_project
    from amom.retrieval import remember

    (project_root / "alpha.py").write_text(
        "def alpha():\n    return 1\n", encoding="utf-8"
    )
    project = database.register_project(project_root)
    index_project(database, project_root)
    remember(database, "alpha decision", root=project_root, category="decision")

    with database.connect() as connection:
        connection.execute("DELETE FROM projects WHERE id=?", (project["id"],))
        assert connection.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM chunk_fts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM symbol_fts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM memory_fts").fetchone()[0] == 0

    # Rowids can be reused after the cascade; the FTS tables must accept them.
    new_memory = remember(database, "global decision", category="decision")
    assert new_memory["id"] == 1


def test_history_is_capped_per_project(database: Database, project_root: Path):
    project = database.register_project(project_root)
    for index in range(510):
        database.record_event(project["id"], "test", f"event {index}")
    for index in range(210):
        database.record_run(project["id"], {"indexed": index})

    with database.connect() as connection:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM project_events WHERE project_id=?",
            (project["id"],),
        ).fetchone()[0]
        run_count = connection.execute(
            "SELECT COUNT(*) FROM project_runs WHERE project_id=?",
            (project["id"],),
        ).fetchone()[0]
    assert event_count == 500
    assert run_count == 200


def test_migrating_twice_is_idempotent(tmp_path: Path):
    path = tmp_path / "memory.sqlite3"
    Database(path)
    Database(path)
    with Database(path).connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_newer_schema_is_refused_instead_of_downgraded(tmp_path: Path):
    path = tmp_path / "future.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    connection.commit()
    connection.close()

    with pytest.raises(RuntimeError, match="newer than the supported"):
        Database(path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_database_and_parent_directory_are_private(tmp_path: Path):
    path = tmp_path / "private" / "nested" / "memory.sqlite3"
    Database(path)

    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_register_project_preserves_custom_names_and_timestamps(
    database: Database, project_root: Path
):
    first = database.register_project(project_root, "Custom Name")
    assert first["name"] == "Custom Name"

    second = database.register_project(project_root)
    assert second["id"] == first["id"]
    assert second["name"] == "Custom Name"
    assert second["last_used_at"] is not None

    renamed = database.register_project(project_root, "Better Name")
    assert renamed["name"] == "Better Name"


def test_concurrent_project_registration_creates_one_row(
    database: Database, project_root: Path
):
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(
            executor.map(lambda _: database.register_project(project_root), range(16))
        )

    assert {result["id"] for result in results} == {results[0]["id"]}
    assert len(database.list_projects()) == 1


def test_list_projects_reports_counts(database: Database, project_root: Path):
    other = project_root.parent / "other"
    other.mkdir()
    database.register_project(project_root)
    database.register_project(other, "Other")
    from amom.retrieval import remember

    remember(database, "project memory", root=project_root)
    remember(database, "global memory", category="global")

    projects = {item["name"]: item for item in database.list_projects()}
    assert projects["sample-project"]["file_count"] == 0
    assert projects["sample-project"]["memory_count"] == 1
    assert projects["Other"]["memory_count"] == 0


def test_memory_update_and_delete_keep_fts_in_sync(database: Database, project_root: Path):
    from amom.retrieval import remember, search_memories

    memory = remember(database, "old authentication convention", root=project_root)
    assert search_memories(database, "authentication", project_root)[0]["id"] == memory["id"]

    updated = database.update_memory(
        memory["id"], content="new authorization convention", category="decision"
    )
    assert updated is not None
    assert updated["content"] == "new authorization convention"

    assert search_memories(database, "authentication", project_root) == []
    results = search_memories(database, "authorization", project_root)
    assert results[0]["category"] == "decision"

    assert database.delete_memory(memory["id"]) is True
    assert database.get_memory(memory["id"]) is None
    assert search_memories(database, "authorization", project_root) == []
    assert database.delete_memory(memory["id"]) is False


def test_project_counts_separate_project_and_global_memories(
    database: Database, project_root: Path
):
    from amom.retrieval import remember

    project = database.register_project(project_root)
    remember(database, "project note", root=project_root)
    remember(database, "global note")

    counts = database.project_counts(project["id"])
    assert counts["memories"] == 1
    assert counts["global_memories"] == 1
