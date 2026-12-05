from __future__ import annotations

from pathlib import Path

import pytest

from amom.indexer import index_project
from amom.retrieval import (
    forget_memory,
    get_context,
    prune_memories,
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


def test_memory_update_preserves_category_when_omitted(
    database, project_root: Path
):
    memory = remember(
        database, "Use constructor injection.", root=project_root, category="decision"
    )
    updated = update_memory(
        database, memory["id"], "Use setter injection.", root=project_root
    )
    assert updated["category"] == "decision"

    reclassified = update_memory(
        database,
        memory["id"],
        "Use setter injection.",
        root=project_root,
        category="convention",
    )
    assert reclassified["category"] == "convention"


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


def test_deduplication_does_not_downgrade_a_durable_category(
    database, project_root: Path
):
    decision = remember(
        database, "Use SQLite WAL mode.", root=project_root, category="decision"
    )
    merged = remember(
        database, "Use SQLite WAL mode.", root=project_root, category="progress"
    )
    assert merged["id"] == decision["id"]
    assert merged["deduplicated"] is True
    assert merged["category"] == "decision"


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


def test_search_code_returns_compact_snippets_by_default(database, tmp_path: Path):
    root = tmp_path / "large"
    root.mkdir()
    lines = [f"# filler line {index}" for index in range(60)]
    lines[40] = "def target_function():"
    lines[41] = "    return 'needle'"
    (root / "large.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    database.register_project(root)
    index_project(database, root)

    compact = search_code(database, root, "target_function")
    assert compact["files"]
    hit = compact["files"][0]
    assert "target_function" in hit["snippet"]
    assert "content" not in hit
    assert len(hit["snippet"].splitlines()) <= 14
    assert hit["end_line"] >= hit["start_line"]

    full = search_code(database, root, "target_function", include_content=True)
    assert full["files"][0]["content"]
    assert len(full["files"][0]["content"]) > len(hit["snippet"])


def test_remember_normalizes_categories_tags_and_importance(database, project_root: Path):
    new_root = project_root / "new-project"
    new_root.mkdir()
    memory = remember(
        database,
        "Never log access tokens.",
        root=new_root,
        category="gotcha",
        tags=["auth", "security", "AUTH"],
        importance=0.97,
    )
    assert memory["category"] == "pitfall"
    assert memory["tags"] == ["auth", "security"]
    assert memory["importance"] == pytest.approx(0.97)
    # Remembering a fact for a new checkout registers that project on demand.
    assert database.get_project(new_root) is not None


def test_near_duplicate_memories_merge_and_keep_the_strongest_metadata(
    database, project_root: Path
):
    first = remember(
        database,
        "Use dependency injection for services.",
        root=project_root,
        category="convention",
        tags=["architecture"],
    )
    second = remember(
        database,
        "Use dependency injection for services",
        root=project_root,
        category="decision",
        tags=["architecture", "testing"],
        importance=0.95,
    )

    assert first["id"] == second["id"]
    assert second["deduplicated"] is True
    assert second["category"] == "decision"
    assert set(second["tags"]) == {"architecture", "testing"}
    assert second["importance"] >= 0.9
    with database.connect() as connection:
        count = connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    assert count == 1


def test_memory_ranking_favors_durable_categories(database, project_root: Path):
    database.register_project(project_root)
    remember(
        database,
        "authentication note for the login page",
        root=project_root,
        category="note",
    )
    remember(
        database,
        "authentication must use short-lived tokens",
        root=project_root,
        category="decision",
    )

    results = search_memories(database, "authentication", project_root)
    assert results[0]["category"] == "decision"


def test_recalled_memories_are_touched_for_future_ranking(database, project_root: Path):
    database.register_project(project_root)
    remember(database, "cache invalidation rule", root=project_root, category="decision")

    first = search_memories(database, "cache invalidation", project_root)
    assert first[0]["access_count"] == 0
    second = search_memories(database, "cache invalidation", project_root)
    assert second[0]["access_count"] >= 1
    assert second[0]["last_accessed_at"] is not None or second[0]["access_count"] >= 1


def test_prune_memories_is_safe_and_requires_a_registered_project(
    database, project_root: Path, tmp_path: Path
):
    database.register_project(project_root)
    progress = remember(
        database, "temporary progress detail", root=project_root, category="progress"
    )
    decision = remember(
        database, "keep this decision", root=project_root, category="decision"
    )
    with database.connect() as connection:
        connection.execute(
            "UPDATE memories SET updated_at = datetime('now', '-120 days')",
        )

    dry = prune_memories(database, root=project_root, older_than_days=90)
    assert dry["matched"] == 1
    assert dry["deleted"] == 0
    assert database.get_memory(progress["id"]) is not None

    applied = prune_memories(
        database, root=project_root, older_than_days=90, dry_run=False
    )
    assert applied["deleted"] == 1
    assert database.get_memory(progress["id"]) is None
    assert database.get_memory(decision["id"]) is not None

    with pytest.raises(ValueError, match="not registered"):
        prune_memories(database, root=tmp_path / "unknown")


def test_context_includes_structure_history_and_stays_within_budget(
    database, project_root: Path
):
    database.register_project(project_root)
    index_project(database, project_root)
    remember(
        database,
        "App is the application entry point",
        root=project_root,
        category="architecture",
    )

    context = get_context(database, project_root, "App", max_tokens=1000)

    assert context["structure"]["file_count"] == 2
    assert context["structure"]["languages"]
    assert context["recent_events"]
    assert context["memories"]
    assert context["limits"]["estimated_tokens"] <= 1000
    assert any(
        event["kind"] == "index.completed" for event in context["recent_events"]
    )


def test_memory_stats_reports_categories_and_stale_candidates(
    database, project_root: Path
):
    database.register_project(project_root)
    remember(database, "a decision", root=project_root, category="decision")
    remember(database, "old progress", root=project_root, category="progress")
    with database.connect() as connection:
        connection.execute(
            "UPDATE memories SET updated_at = datetime('now', '-120 days') "
            "WHERE category='progress'"
        )

    stats = database.memory_stats(database.get_project(project_root)["id"])
    categories = {item["category"] for item in stats["by_category"]}
    assert {"decision", "progress"} <= categories
    assert stats["stale_candidates"] == 1
