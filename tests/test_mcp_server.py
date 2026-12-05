from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session

from amom.database import Database
from amom.mcp_server import build_server


def make_project(root: Path, class_name: str) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "src" / "service.py").write_text(
        f"class {class_name}:\n    pass\n", encoding="utf-8"
    )
    return root


def roots_callback(*projects: Path):
    async def callback(_context):
        return types.ListRootsResult(
            roots=[
                types.Root(uri=project.resolve().as_uri(), name=project.name)
                for project in projects
            ]
        )

    return callback


_RETRIEVAL_TOOLS = {
    "memory_begin_task",
    "memory_get_context",
    "memory_search",
    "memory_search_code",
    "memory_recall",
}


async def raw_call(session, name: str, arguments: dict | None = None):
    """Call a tool without injecting a response format."""
    result = await session.call_tool(name, arguments or {})
    text = "".join(
        block.text for block in result.content if getattr(block, "type", "") == "text"
    )
    return result.isError, text


async def call(
    session,
    name: str,
    arguments: dict | None = None,
    *,
    response_format: str | None = None,
):
    """Call a tool, defaulting retrieval tools to JSON for structural assertions.

    Compact text is the production default; tests that inspect fields opt into
    JSON explicitly, while the compact-output tests use ``response_format``.
    """
    args = dict(arguments or {})
    if response_format is not None:
        args["response_format"] = response_format
    elif name in _RETRIEVAL_TOOLS:
        args.setdefault("response_format", "json")
    result = await session.call_tool(name, args)
    text = "".join(
        block.text for block in result.content if getattr(block, "type", "") == "text"
    )
    try:
        payload = json.loads(text) if text else None
    except json.JSONDecodeError:
        payload = text
    return result.isError, payload, text


def run_session(runtime, callback, scenario):
    async def runner():
        async with create_connected_server_and_client_session(
            runtime.server, list_roots_callback=callback
        ) as session:
            return await scenario(session)

    return asyncio.run(runner())


def test_client_roots_scope_task_memories_to_the_real_project(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("shared rules\n", encoding="utf-8")
    project = make_project(tmp_path / "real-project", "AuthService")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=workspace, watch=False)

    async def scenario(session):
        error, payload, _ = await call(
            session, "memory_begin_task", {"query": "AuthService"}
        )
        assert error is False
        assert payload["project_root"] == str(project.resolve())
        assert payload["project_source"] == "client-root"
        assert payload["shared_workspace"] is False
        assert payload["files"]
        assert payload["symbols"]

        error, finished, _ = await call(
            session,
            "memory_finish_task",
            {
                "summary": "Detected the active checkout correctly.",
                "decisions": ["Use client roots when the server is shared."],
                "pitfalls": [""],
            },
        )
        assert error is False
        assert finished["count"] == 2
        assert finished["project_root"] == str(project.resolve())

        error, projects, _ = await call(session, "memory_projects")
        assert error is False
        assert [item["name"] for item in projects["projects"]] == ["real-project"]
        return finished

    try:
        finished = run_session(runtime, roots_callback(project), scenario)
    finally:
        runtime.close()

    with database.connect() as connection:
        rows = connection.execute(
            """SELECT p.root, m.content FROM memories m
               JOIN projects p ON p.id = m.project_id"""
        ).fetchall()
    assert len(rows) == 2
    assert {row["root"] for row in rows} == {str(project.resolve())}
    assert finished["project"] == "real-project"


def test_memory_use_project_switches_and_isolates_projects(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    first = make_project(tmp_path / "first", "FirstService")
    second = make_project(tmp_path / "second", "SecondService")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=workspace, watch=False)

    async def scenario(session):
        error, payload, _ = await call(
            session, "memory_begin_task", {"query": "FirstService"}
        )
        assert error is False
        assert payload["project"] == "first"

        error, switched, _ = await call(
            session, "memory_use_project", {"project_root": str(second)}
        )
        assert error is False
        assert switched["project"] == "second"
        assert switched["registered"] is True

        error, finished, _ = await call(
            session,
            "memory_finish_task",
            {"summary": "second project fact", "decisions": ["second project decision"]},
        )
        assert error is False
        assert finished["project"] == "second"

        error, recalled, _ = await call(
            session, "memory_recall", {"query": "decision"}
        )
        assert error is False
        assert [item["content"] for item in recalled["memories"]] == [
            "second project decision"
        ]

    try:
        run_session(runtime, roots_callback(first), scenario)
    finally:
        runtime.close()

    with database.connect() as connection:
        rows = connection.execute(
            """SELECT p.name, m.content FROM memories m
               JOIN projects p ON p.id = m.project_id"""
        ).fetchall()
    assert {(row["name"], row["content"]) for row in rows} == {
        ("second", "second project fact"),
        ("second", "second project decision"),
    }


def test_recall_does_not_leak_other_projects(tmp_path: Path):
    first = make_project(tmp_path / "first", "FirstService")
    second = make_project(tmp_path / "second", "SecondService")
    database = Database(tmp_path / "db.sqlite3")

    def save_in(project: Path, summary: str):
        runtime = build_server(database=database, root=tmp_path, watch=False)

        async def scenario(session):
            _, _, _ = await call(
                session, "memory_use_project", {"project_root": str(project)}
            )
            error, payload, _ = await call(
                session, "memory_finish_task", {"summary": summary}
            )
            assert error is False
            return payload

        try:
            return run_session(runtime, roots_callback(project), scenario)
        finally:
            runtime.close()

    save_in(first, "first only fact")
    save_in(second, "second only fact")

    runtime = build_server(database=database, root=tmp_path, watch=False)

    async def scenario(session):
        await call(session, "memory_use_project", {"project_root": str(first)})
        error, recalled, _ = await call(session, "memory_recall", {"query": "fact"})
        assert error is False
        return recalled

    try:
        recalled = run_session(runtime, roots_callback(first), scenario)
    finally:
        runtime.close()

    assert [item["content"] for item in recalled["memories"]] == ["first only fact"]


def test_shared_workspace_warns_and_supports_explicit_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project = make_project(tmp_path / "project", "ProjectService")
    database = Database(tmp_path / "memory.sqlite3")
    monkeypatch.setattr("amom.config.SHARED_WORKSPACE_DIR", workspace.resolve())
    monkeypatch.setattr("amom.projects.detect_process_project", lambda: None)
    runtime = build_server(database=database, root=workspace, watch=False)

    async def scenario(session):
        error, payload, _ = await call(
            session, "memory_begin_task", {"query": "ProjectService"}
        )
        assert error is False
        assert payload["shared_workspace"] is True
        assert payload["project_source"] == "configured"
        assert "memory_use_project" in payload["warning"]

        error, explicit, _ = await call(
            session,
            "memory_begin_task",
            {"query": "ProjectService", "project_root": str(project)},
        )
        assert error is False
        assert explicit["project_root"] == str(project.resolve())
        assert explicit["project_source"] == "explicit"

        # An explicit root is sticky for the rest of the session.
        error, later, _ = await call(session, "memory_finish_task", {"summary": "fact"})
        assert error is False
        assert later["project"] == "project"

    try:
        run_session(runtime, None, scenario)
    finally:
        runtime.close()

    with database.connect() as connection:
        rows = connection.execute(
            """SELECT p.name FROM memories m JOIN projects p ON p.id=m.project_id"""
        ).fetchall()
    assert [row["name"] for row in rows] == ["project"]


def test_task_tools_search_status_and_memory_crud(tmp_path: Path):
    project = make_project(tmp_path / "project", "TaskService")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=project, watch=False)

    async def scenario(session):
        error, context, _ = await call(
            session, "memory_get_context", {"query": "TaskService", "max_tokens": 500}
        )
        assert error is False
        assert context["symbols"]

        error, search, _ = await call(
            session, "memory_search_code", {"query": "TaskService"}
        )
        assert error is False
        assert search["files"]

        error, index, _ = await call(session, "memory_index_project")
        assert error is False
        assert index["indexed"] == 0
        assert index["unchanged"] >= 1

        error, remembered, _ = await call(
            session,
            "memory_remember",
            {"content": "Use the task service boundary.", "category": "decision"},
        )
        assert error is False
        memory_id = remembered["memory"]["id"]

        error, updated, _ = await call(
            session,
            "memory_update",
            {
                "memory_id": memory_id,
                "content": "Use the task service boundary only.",
                "category": "decision",
            },
        )
        assert error is False
        assert updated["memory"]["content"].endswith("only.")

        error, status, _ = await call(session, "memory_status")
        assert error is False
        assert status["registered"] is True
        assert status["counts"]["memories"] == 1

        error, forgotten, _ = await call(
            session, "memory_forget", {"memory_id": memory_id}
        )
        assert error is False
        assert forgotten["deleted"] is True

        error, recalled, _ = await call(
            session, "memory_recall", {"query": "task service boundary"}
        )
        assert error is False
        assert recalled["memories"] == []

    try:
        run_session(runtime, roots_callback(project), scenario)
    finally:
        runtime.close()


def test_finish_task_deduplicates_items_within_a_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project = make_project(tmp_path / "project", "DedupService")
    database = Database(tmp_path / "db.sqlite3")
    monkeypatch.setattr("amom.projects.detect_process_project", lambda: None)
    runtime = build_server(database=database, root=project, watch=False)

    async def scenario(session):
        error, payload, _ = await call(
            session,
            "memory_finish_task",
            {
                "summary": "same fact",
                "decisions": ["same fact", "distinct decision"],
                "discoveries": ["", "  "],
                "pitfalls": [],
                "unresolved": [],
            },
        )
        assert error is False
        assert payload["count"] == 2

    try:
        run_session(runtime, None, scenario)
    finally:
        runtime.close()


def test_invalid_tool_arguments_surface_as_errors(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    database = Database(tmp_path / "db.sqlite3")
    runtime = build_server(database=database, root=workspace, watch=False)

    async def scenario(session):
        error, _, text = await call(
            session, "memory_begin_task", {"query": "anything", "project_root": "/"}
        )
        assert error is True
        assert "Refusing to register" in text

        error, _, text = await call(
            session, "memory_update", {"memory_id": 999, "content": "missing"}
        )
        assert error is True
        assert "does not exist" in text

    try:
        run_session(runtime, None, scenario)
    finally:
        runtime.close()


def test_retrieval_tools_default_to_compact_text_and_offer_locations(
    tmp_path: Path,
):
    project = make_project(tmp_path / "project", "CatalogService")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=project, watch=False)

    async def scenario(session):
        error, remembered, _ = await call(
            session,
            "memory_remember",
            {
                "content": "CatalogService owns the catalog boundary.",
                "category": "architecture",
            },
        )
        assert error is False
        memory_id = remembered["memory"]["id"]

        error, compact = await raw_call(
            session, "memory_search", {"query": "CatalogService"}
        )
        assert error is False
        assert compact.startswith("# amom:")
        assert "F src/service.py:" in compact
        assert f"M #{memory_id} architecture" in compact
        assert '"snippet"' not in compact

        error, json_text = await raw_call(
            session,
            "memory_search",
            {"query": "CatalogService", "response_format": "json"},
        )
        assert error is False
        assert json.loads(json_text)["files"]
        assert len(compact) < len(json_text) * 0.65

        error, locations = await raw_call(
            session,
            "memory_search_code",
            {"query": "CatalogService", "response_format": "locations"},
        )
        assert error is False
        assert "F src/service.py:" in locations
        assert "class CatalogService" not in locations

        error, started = await raw_call(
            session, "memory_begin_task", {"query": "CatalogService"}
        )
        assert error is False
        assert started.startswith("# amom:")
        assert "q: CatalogService" in started
        assert "python:1" in started

        error, recalled = await raw_call(
            session, "memory_recall", {"query": "catalog boundary"}
        )
        assert error is False
        assert recalled.startswith("# amom:")
        assert f"M #{memory_id} architecture" in recalled

        error, rejected = await raw_call(
            session,
            "memory_search",
            {"query": "CatalogService", "response_format": "verbose"},
        )
        assert error is True
        assert "Unknown response format" in rejected

    try:
        run_session(runtime, roots_callback(project), scenario)
    finally:
        runtime.close()


def test_extended_task_tools_expose_structure_history_and_compact_search(
    tmp_path: Path,
):
    project = make_project(tmp_path / "project", "CatalogService")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=project, watch=False)

    async def scenario(session):
        # An empty query is valid and returns orientation context instead of
        # forcing the agent to invent a search phrase before looking around.
        error, started, _ = await call(session, "memory_begin_task")
        assert error is False
        assert started["structure"]["file_count"] == 1
        assert started["structure"]["languages"]["python"]["files"] == 1
        assert started["files"] == []
        assert started["recent_events"]

        error, remembered, _ = await call(
            session,
            "memory_remember",
            {
                "content": "CatalogService uses the repository boundary.",
                "category": "architecture",
                "tags": ["catalog", "boundary"],
                "importance": 0.95,
            },
        )
        assert error is False
        assert remembered["memory"]["tags"] == ["catalog", "boundary"]
        assert remembered["memory"]["importance"] >= 0.9

        error, search, _ = await call(
            session, "memory_search", {"query": "CatalogService"}
        )
        assert error is False
        assert search["files"]
        assert search["symbols"]
        assert search["memories"]
        assert search["returned"] == (
            len(search["files"]) + len(search["symbols"]) + len(search["memories"])
        )

        error, structure, _ = await call(
            session, "memory_project_structure", {"include_tree": True}
        )
        assert error is False
        assert structure["registered"] is True
        assert structure["structure"]["file_count"] == 1
        assert any("src/service.py" in line for line in structure["structure"]["tree"])

        error, history, _ = await call(session, "memory_history")
        assert error is False
        assert history["registered"] is True
        kinds = {event["kind"] for event in history["events"]}
        assert {"project.registered", "index.completed", "structure.saved"} <= kinds
        assert history["runs"]

        error, status, _ = await call(session, "memory_status")
        assert error is False
        assert status["registered"] is True
        assert status["status"]["memory_stats"]["by_category"]
        assert status["status"]["structure"]["file_count"] == 1
        assert status["version"]

    try:
        run_session(runtime, roots_callback(project), scenario)
    finally:
        runtime.close()


def test_minimal_defaults_cap_output_and_skip_the_structure_tree(tmp_path: Path):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    for index in range(6):
        (project / "src" / f"module_{index}.py").write_text(
            f"class TokenService{index}:\n"
            "    def handle(self, token):\n"
            "        return token\n",
            encoding="utf-8",
        )
    (project / "README.md").write_text("# Token services\n", encoding="utf-8")
    database = Database(tmp_path / "memory.sqlite3")
    runtime = build_server(database=database, root=project, watch=False)

    async def scenario(session):
        for index in range(4):
            error, _, _ = await call(
                session,
                "memory_remember",
                {
                    "content": f"Token service boundary rule {index}.",
                    "category": "architecture",
                },
            )
            assert error is False

        error, compact = await raw_call(
            session, "memory_begin_task", {"query": "TokenService"}
        )
        assert error is False
        assert compact.startswith("# amom:")
        assert compact.count("\nF ") <= 3
        assert compact.count("\nS ") <= 2
        assert compact.count("\nM ") <= 2
        assert len(compact) < 1200

        error, search = await raw_call(
            session, "memory_search", {"query": "TokenService"}
        )
        assert error is False
        assert search.count("\nF ") <= 2
        assert search.count("\nS ") <= 2
        assert search.count("\nM ") <= 2
        assert len(search) < 900

        error, raw_json = await raw_call(
            session,
            "memory_search",
            {"query": "TokenService", "response_format": "json"},
        )
        assert error is False
        payload = json.loads(raw_json)
        assert len(payload["files"]) <= 2
        assert len(payload["memories"]) <= 2

        error, raw_context = await raw_call(
            session,
            "memory_begin_task",
            {"query": "TokenService", "response_format": "json"},
        )
        assert error is False
        context = json.loads(raw_context)
        assert len(context["files"]) <= 3
        assert len(context["memories"]) <= 3

        error, raw_structure = await raw_call(session, "memory_project_structure")
        assert error is False
        structure = json.loads(raw_structure)
        assert structure["structure"]["tree"] == []

        error, raw_history = await raw_call(session, "memory_history")
        assert error is False
        assert len(json.loads(raw_history)["events"]) <= 8

    try:
        run_session(runtime, roots_callback(project), scenario)
    finally:
        runtime.close()
