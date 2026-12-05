from __future__ import annotations

import json
from pathlib import Path

from amom.indexer import index_project
from amom.structure import (
    build_structure,
    get_structure,
    save_structure,
    structure_from_index,
    structure_summary,
)


def make_project(root: Path) -> Path:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (root / "src" / "main.py").write_text(
        "from pkg.service import run\n\nclass App:\n    pass\n", encoding="utf-8"
    )
    (root / "src" / "pkg" / "service.py").write_text(
        "def run():\n    return 1\n", encoding="utf-8"
    )
    return root


def test_build_structure_summarizes_languages_directories_and_entry_points(
    tmp_path: Path, database
):
    root = make_project(tmp_path / "project")
    database.register_project(root)
    index_project(database, root)
    project = database.get_project(root)

    structure = build_structure(database, project["id"])

    assert structure["file_count"] == 4
    assert structure["symbol_count"] == 2
    assert structure["total_lines"] >= 5
    assert structure["languages"]["python"]["files"] == 2
    assert "src" in structure["directories"]
    assert "src/pkg" in structure["directories"]
    assert "README.md" in structure["entry_points"]
    assert "pyproject.toml" in structure["entry_points"]
    assert "src/main.py" in structure["entry_points"]
    assert any("src/main.py" in line for line in structure["tree"])
    assert structure["structure_hash"]


def test_save_structure_is_idempotent_unless_forced(tmp_path: Path, database):
    root = make_project(tmp_path / "project")
    database.register_project(root)
    index_project(database, root)
    project = database.get_project(root)

    first = save_structure(database, project["id"], force=True)
    assert first is not None
    assert get_structure(database, project["id"])["id"] == first["id"]

    assert save_structure(database, project["id"]) is None

    forced = save_structure(database, project["id"], force=True)
    assert forced is not None
    assert forced["id"] != first["id"]

    events = database.list_events(project["id"], kind="structure")
    # The indexer saved the first snapshot; the two forced saves add two more.
    assert len(events) == 3
    assert events[0]["detail"]["snapshot_id"] == forced["id"]


def test_structure_snapshot_prunes_old_rows(tmp_path: Path, database):
    root = make_project(tmp_path / "project")
    database.register_project(root)
    index_project(database, root)
    project = database.get_project(root)

    for _ in range(25):
        save_structure(database, project["id"], force=True)

    with database.connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM project_snapshots WHERE project_id=?",
            (project["id"],),
        ).fetchone()[0]
    assert count == 20


def test_structure_from_index_builds_when_missing(tmp_path: Path, database):
    root = make_project(tmp_path / "project")
    database.register_project(root)
    index_project(database, root)
    project = database.get_project(root)

    with database.connect() as connection:
        connection.execute(
            "DELETE FROM project_snapshots WHERE project_id=?", (project["id"],)
        )

    structure = structure_from_index(database, project["id"])
    assert structure["created_at"] is None
    assert structure["file_count"] == 4


def test_structure_summary_is_compact(tmp_path: Path, database):
    root = make_project(tmp_path / "project")
    database.register_project(root)
    index_project(database, root)
    project = database.get_project(root)
    structure = build_structure(database, project["id"])

    summary = structure_summary(structure, limit=2)

    assert summary is not None
    assert len(summary["languages"]) <= 2
    assert len(summary["directories"]) <= 2
    assert summary["structure_hash"] == structure["structure_hash"]
    # The full tree is intentionally not part of the task-start summary.
    assert "tree" not in summary
    assert len(json.dumps(summary)) < len(json.dumps(structure))


def test_structure_summary_handles_missing_snapshot():
    assert structure_summary(None) is None
