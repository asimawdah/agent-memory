from __future__ import annotations

from pathlib import Path

import pytest

from agent_memory.indexer import index_project
from agent_memory.retrieval import (
    forget_memory,
    get_context,
    remember,
    search_code,
    search_memories,
    update_memory,
)


def test_memories_are_isolated_per_project(
    database, project_root: Path, other_project: Path
):
    database.register_project(project_root)
    database.register_project(other_project)
    remember(database, "project alpha authentication decision", root=project_root)
    remember(database, "project beta billing decision", root=other_project)
    remember(database, "shared global workflow decision")

    alpha = search_memories(database, "decision", project_root)
    beta = search_memories(database, "decision", other_project)

    contents = {item["content"] for item in alpha}
    assert "project alpha authentication decision" in contents
    assert "project beta billing decision" not in contents
    # Global memories are intentionally visible from every project.
    assert "shared global workflow decision" in contents
    assert {item["content"] for item in beta} == {
        "project beta billing decision",
        "shared global workflow decision",
    }


def test_search_for_unknown_project_returns_only_global_memories(
    database, project_root: Path
):
    database.register_project(project_root)
    remember(database, "known project note", root=project_root)
    remember(database, "global note")

    results = search_memories(database, "note", project_root / "missing")
    assert [item["content"] for item in results] == ["global note"]


def test_memory_crud_enforces_project_ownership(
    database, project_root: Path, other_project: Path
):
    database.register_project(project_root)
    database.register_project(other_project)
    project_memory = remember(database, "owned by alpha", root=project_root)
    global_memory = remember(database, "global rule")

    with pytest.raises(ValueError, match="another project"):
        update_memory(
            database,
            project_memory["id"],
            "stolen",
            root=other_project,
        )
    with pytest.raises(ValueError, match="global"):
        update_memory(database, global_memory["id"], "changed", root=project_root)
    with pytest.raises(ValueError, match="global"):
        forget_memory(database, global_memory["id"], root=project_root)
    with pytest.raises(ValueError, match="another project"):
        forget_memory(database, project_memory["id"], root=other_project)
    with pytest.raises(ValueError, match="Provide a project root"):
        forget_memory(database, project_memory["id"])

    updated = update_memory(
        database,
        global_memory["id"],
        "updated global rule",
        global_scope=True,
        category="workflow",
    )
    assert updated["content"] == "updated global rule"
    assert forget_memory(database, global_memory["id"], global_only=True)["deleted"]
    assert database.get_memory(global_memory["id"]) is None


def test_memory_validation_and_deduplication(database, project_root: Path):
    with pytest.raises(ValueError, match="empty"):
        remember(database, "   ", root=project_root)
    with pytest.raises(ValueError, match="limited"):
        remember(database, "x" * 20_001, root=project_root)

    first = remember(database, "same fact", root=project_root, category="note")
    second = remember(database, "same fact", root=project_root, category="decision")
    assert first["id"] == second["id"]
    assert second["deduplicated"] is True
    assert second["category"] == "decision"
    with database.connect() as connection:
        count = connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    assert count == 1


def test_single_character_and_symbol_only_queries_do_not_crash(
    database, project_root: Path
):
    (project_root / "src" / "coords.py").write_text("x = 1\n", encoding="utf-8")
    index_project(database, project_root)
    remember(database, "x marks the coordinate", root=project_root)

    assert search_code(database, project_root, "x")["files"]
    assert search_memories(database, "x", project_root)
    assert search_code(database, project_root, "!!! ???")["files"] == []
    assert search_memories(database, "!!! ???") == []


def test_context_pack_prunes_dependencies_with_removed_files(
    tmp_path: Path, database
):
    root = tmp_path / "large-project"
    (root / "src").mkdir(parents=True)
    for index in range(12):
        module = root / "src" / f"module_{index}.py"
        module.write_text(
            "from src.shared import helper\n\n"
            f"def function_{index}():\n"
            "    return helper()\n"
            + ("# padding context for truncation\n" * 40),
            encoding="utf-8",
        )
    (root / "src" / "shared.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    database.register_project(root)
    index_project(database, root)

    context = get_context(database, root, "helper function", max_tokens=60, limit=20)

    assert context["limits"]["truncated"] is True
    remaining = {item["path"] for item in context["files"]}
    remaining.update(item["path"] for item in context["symbols"])
    for edge in context["dependencies"]:
        assert edge["source"] in remaining
        assert edge["target"] in remaining


def test_context_requires_a_registered_project(database, tmp_path: Path):
    with pytest.raises(ValueError, match="not registered"):
        get_context(database, tmp_path / "missing", "anything")
