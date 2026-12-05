from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from amom.database import Database
from amom.indexer import _chunks, index_project
from amom.locks import project_index_lock, project_lock_path


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("class App:\n    pass\n", encoding="utf-8")
    (root / "README.md").write_text("# Project\n", encoding="utf-8")
    return root


def test_chunk_overlap_must_be_smaller_than_size():
    with pytest.raises(ValueError, match="overlap"):
        list(_chunks("one\ntwo", size=2, overlap=2))
    with pytest.raises(ValueError, match="positive"):
        list(_chunks("one", size=0))
    with pytest.raises(ValueError, match="non-negative"):
        list(_chunks("one", size=2, overlap=-1))


def test_chunks_cover_the_file_and_respect_overlap():
    text = "\n".join(f"line {index}" for index in range(25))
    chunks = list(_chunks(text, size=10, overlap=2))

    assert chunks[0][:2] == (1, 10)
    assert chunks[-1][1] == 25
    assert all(end - start + 1 <= 10 for start, end, _ in chunks)
    assert chunks[1][0] == chunks[0][1] - 1


def test_indexer_skips_secrets_databases_binaries_and_symlinks(tmp_path: Path):
    root = make_project(tmp_path)
    (root / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (root / "private.sqlite3").write_text("secret", encoding="utf-8")
    (root / "binary.py").write_bytes(b"class Binary:\x00\n")
    outside = tmp_path / "outside.py"
    outside.write_text("class Outside:\n    pass\n", encoding="utf-8")
    (root / "link.py").symlink_to(outside)

    database = Database(tmp_path / "memory.sqlite3")
    result = index_project(database, root)

    with database.connect() as connection:
        paths = {row["path"] for row in connection.execute("SELECT path FROM files")}
    assert paths == {"src/app.py", "README.md"}
    assert result.skipped == 1  # binary content
    assert result.indexed == 2


def test_file_limit_stops_scan_without_deleting_unseen_files(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    index_project(database, root)
    with database.connect() as connection:
        known_paths = {
            row["path"] for row in connection.execute("SELECT path FROM files")
        }

    for index in range(5):
        (root / f"extra_{index}.py").write_text(
            f"def extra_{index}():\n    pass\n", encoding="utf-8"
        )
    result = index_project(database, root, max_files=2)

    assert result.truncated is True
    assert result.deleted == 0
    with database.connect() as connection:
        stored_paths = {
            row["path"] for row in connection.execute("SELECT path FROM files")
        }
    assert known_paths <= stored_paths


def test_concurrent_indexing_is_serialized_and_consistent(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    (root / "src" / "extra.py").write_text("class Extra:\n    pass\n", encoding="utf-8")

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: index_project(database, root), range(4)))

    assert all(result.indexed >= 0 for result in results)
    with database.connect() as connection:
        duplicates = connection.execute(
            """SELECT path, COUNT(*) AS count FROM files
               GROUP BY path HAVING count > 1"""
        ).fetchall()
        chunks = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    assert duplicates == []
    assert chunks >= 3


def test_project_lock_files_are_outside_the_project(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")

    with project_index_lock(database.path, root):
        pass

    lock_path = project_lock_path(database.path, root)
    assert lock_path.is_file()
    assert root not in lock_path.parents


@pytest.mark.skipif(os.name == "nt", reason="POSIX path semantics")
def test_project_lock_path_is_stable_for_equivalent_roots(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    assert project_lock_path(database.path, root) == project_lock_path(
        database.path, root / "."
    )


def test_gitignore_negation_reincludes_a_file(tmp_path: Path):
    root = make_project(tmp_path)
    (root / ".gitignore").write_text("*.py\ngenerated/\n!keep.py\n", encoding="utf-8")
    (root / "keep.py").write_text("class Keep:\n    pass\n", encoding="utf-8")
    (root / "drop.py").write_text("class Drop:\n    pass\n", encoding="utf-8")
    (root / "generated").mkdir()
    (root / "generated" / "inside.py").write_text("x = 1\n", encoding="utf-8")

    database = Database(tmp_path / "memory.sqlite3")
    index_project(database, root)

    with database.connect() as connection:
        paths = {row["path"] for row in connection.execute("SELECT path FROM files")}
    assert paths == {"README.md", "keep.py", ".gitignore"}


def test_nested_gitignore_can_reinclude_a_parent_ignored_file(tmp_path: Path):
    root = make_project(tmp_path)
    (root / ".gitignore").write_text("*.py\n", encoding="utf-8")
    (root / "src" / ".gitignore").write_text("!app.py\n", encoding="utf-8")

    database = Database(tmp_path / "memory.sqlite3")
    index_project(database, root)

    with database.connect() as connection:
        paths = {row["path"] for row in connection.execute("SELECT path FROM files")}
    assert paths == {"README.md", "src/app.py", ".gitignore", "src/.gitignore"}


def test_git_info_exclude_is_honored_and_can_be_overridden(tmp_path: Path):
    root = make_project(tmp_path)
    (root / ".git" / "info").mkdir(parents=True)
    (root / ".git" / "info" / "exclude").write_text(
        "hidden.py\nvisible.py\n", encoding="utf-8"
    )
    (root / ".gitignore").write_text("!visible.py\n", encoding="utf-8")
    (root / "hidden.py").write_text("class Hidden:\n    pass\n", encoding="utf-8")
    (root / "visible.py").write_text("class Visible:\n    pass\n", encoding="utf-8")

    database = Database(tmp_path / "memory.sqlite3")
    index_project(database, root)

    with database.connect() as connection:
        paths = {row["path"] for row in connection.execute("SELECT path FROM files")}
    assert "hidden.py" not in paths
    assert "visible.py" in paths


def test_index_records_line_counts_runs_events_and_structure(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    result = index_project(database, root, trigger="cli")
    project = database.get_project(root)

    assert result.duration_seconds >= 0
    runs = database.list_runs(project["id"])
    assert runs[0]["trigger"] == "cli"
    assert runs[0]["indexed"] == result.indexed

    events = database.list_events(project["id"])
    kinds = {event["kind"] for event in events}
    assert {"project.registered", "index.completed", "structure.saved"} <= kinds

    with database.connect() as connection:
        line_counts = {
            row["path"]: row["line_count"]
            for row in connection.execute("SELECT path, line_count FROM files")
        }
    assert line_counts["src/app.py"] == 2
    assert line_counts["README.md"] == 1


def test_index_backfills_line_counts_for_legacy_rows(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    index_project(database, root)

    with database.connect() as connection:
        connection.execute("UPDATE files SET line_count = 0")

    result = index_project(database, root)

    assert result.unchanged == 2
    with database.connect() as connection:
        line_counts = [
            row["line_count"]
            for row in connection.execute("SELECT line_count FROM files")
        ]
    assert line_counts and all(value > 0 for value in line_counts)
