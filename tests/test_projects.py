from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from agent_memory.config import SHARED_WORKSPACE_DIR
from agent_memory.database import Database
from agent_memory.projects import (
    ProjectResolver,
    detect_process_project,
    path_from_root_uri,
)


class FakeRoot:
    def __init__(self, uri: str):
        self.uri = uri


class FakeResult:
    def __init__(self, *paths: Path):
        self.roots = [FakeRoot(path.as_uri()) for path in paths]


class FakeSession:
    def __init__(self, *paths: Path):
        self.paths = paths
        self.calls = 0

    async def list_roots(self) -> FakeResult:
        self.calls += 1
        return FakeResult(*self.paths)


class FakeContext:
    def __init__(self, *paths: Path):
        self.session = FakeSession(*paths)


def resolve(resolver: ProjectResolver, ctx: Any = None, project_root: str | None = None):
    return asyncio.run(resolver.resolve(project_root, ctx))


def test_path_from_root_uri_handles_file_uris_and_plain_paths(tmp_path: Path):
    spaced = tmp_path / "with space"
    spaced.mkdir()
    assert path_from_root_uri(spaced.as_uri()) == spaced
    assert path_from_root_uri(str(spaced)) == spaced
    assert path_from_root_uri("https://example.test/project") is None


def test_configured_root_is_used_without_client_roots(tmp_path: Path):
    root = tmp_path / "configured"
    root.mkdir()
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), root)

    resolved = resolve(resolver)

    assert resolved.root == root.resolve()
    assert resolved.source == "configured"
    assert resolved.shared_workspace is False


def test_client_roots_take_precedence_over_configured_root(tmp_path: Path, monkeypatch):
    configured = tmp_path / "workspace"
    configured.mkdir()
    project = tmp_path / "real-project"
    project.mkdir()
    monkeypatch.setattr("agent_memory.projects.detect_process_project", lambda: None)
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), configured)

    resolved = resolve(resolver, FakeContext(project))

    assert resolved.root == project.resolve()
    assert resolved.source == "client-root"


def test_client_roots_prefer_the_workspace_containing_the_process(
    tmp_path: Path, monkeypatch
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    nested = second / "app"
    nested.mkdir(parents=True)
    first.mkdir()
    database = Database(tmp_path / "db.sqlite3")
    resolver = ProjectResolver(database, first)
    monkeypatch.chdir(nested)
    monkeypatch.setattr("agent_memory.projects.detect_process_project", lambda: None)

    resolved = resolve(resolver, FakeContext(first, second))

    assert resolved.root == second.resolve()


def test_client_roots_are_cached_for_repeated_tool_calls(tmp_path: Path):
    project = tmp_path / "project"
    project.mkdir()
    ctx = FakeContext(project)
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), tmp_path)

    first = resolve(resolver, ctx)
    second = resolve(resolver, ctx)

    assert first.root == second.root == project.resolve()
    assert ctx.session.calls == 1


def test_explicit_selection_is_sticky(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), tmp_path)

    chosen = resolve(resolver, FakeContext(first), str(second))
    later = resolve(resolver, FakeContext(first))

    assert chosen.root == second.resolve()
    assert chosen.source == "explicit"
    assert later.root == second.resolve()
    assert later.source == "explicit"


def test_environment_project_root_selects_the_project(tmp_path: Path, monkeypatch):
    project = tmp_path / "environment-project"
    project.mkdir()
    monkeypatch.setenv("AGENT_MEMORY_PROJECT_ROOT", str(project))
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), tmp_path)

    resolved = resolve(resolver, FakeContext(tmp_path))

    assert resolved.root == project.resolve()
    assert resolved.source == "environment"


def test_shared_workspace_is_flagged(tmp_path: Path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(
        "agent_memory.config.SHARED_WORKSPACE_DIR", workspace.resolve()
    )
    monkeypatch.setattr("agent_memory.projects.detect_process_project", lambda: None)
    resolver = ProjectResolver(Database(tmp_path / "db.sqlite3"), workspace)

    resolved = resolve(resolver)

    assert resolved.shared_workspace is True


def test_process_directory_fallback_requires_a_project_marker(tmp_path: Path, monkeypatch):
    project = tmp_path / "app"
    nested = project / "src" / "feature"
    nested.mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname='app'\n", encoding="utf-8")
    monkeypatch.chdir(nested)

    assert detect_process_project() == project.resolve()

    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.chdir(bare)
    assert detect_process_project() is None


def test_unsafe_project_roots_are_rejected(tmp_path: Path, monkeypatch):
    database = Database(tmp_path / "db.sqlite3")
    monkeypatch.delenv("AGENT_MEMORY_ALLOW_UNSAFE_ROOT", raising=False)

    with pytest.raises(ValueError, match="Refusing to register"):
        database.register_project(Path("/"))
    with pytest.raises(ValueError, match="Refusing to register"):
        database.register_project(Path.home())

    monkeypatch.setenv("AGENT_MEMORY_ALLOW_UNSAFE_ROOT", "1")
    # Registration is now allowed, but this test only checks the guard message;
    # indexing the real home directory would be unacceptably slow.
    from agent_memory.database import Database as DatabaseClass

    assert DatabaseClass._validate_root(tmp_path) == tmp_path.resolve()


def test_shared_workspace_path_is_recognized(tmp_path: Path, monkeypatch):
    from agent_memory import config

    monkeypatch.setattr(config, "SHARED_WORKSPACE_DIR", tmp_path.resolve())
    assert config.is_shared_workspace(tmp_path) is True
    assert config.is_shared_workspace(tmp_path / "elsewhere") is False
    assert SHARED_WORKSPACE_DIR.name == "workspace"
