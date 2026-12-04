from __future__ import annotations

import json
from pathlib import Path

from amom.database import Database
from amom.indexer import index_project
from amom.retrieval import get_context, remember, search_code, search_memories


def test_public_library_exports():
    import amom

    assert amom.Database is Database
    assert amom.remember is remember
    assert amom.search_code is search_code


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "sample-app"
    (root / "src" / "auth").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (root / "Dockerfile").write_text("FROM python:3.13-slim\n", encoding="utf-8")
    (root / "src" / "auth" / "repository.py").write_text(
        "class AuthRepository:\n"
        "    def login(self, email: str, password: str):\n"
        "        return authenticate(email, password)\n",
        encoding="utf-8",
    )
    (root / "src" / "auth" / "service.py").write_text(
        "from src.auth.repository import AuthRepository\n\n"
        "def login_user(email, password):\n"
        "    return AuthRepository().login(email, password)\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_auth.py").write_text(
        "def test_login_rejects_invalid_password():\n    assert True\n", encoding="utf-8"
    )
    (root / "ignored.py").write_text("def should_not_be_indexed(): pass\n", encoding="utf-8")
    (root / ".env").write_text("API_KEY=do-not-index\n", encoding="utf-8")
    (root / ".env.example").write_text("API_URL=https://example.test\n", encoding="utf-8")
    return root


def test_incremental_index_and_search(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)

    first = index_project(database, root)
    assert first.indexed == 6
    assert first.symbols >= 3

    search = search_code(database, root, "AuthRepository login")
    assert any("repository.py" in item["path"] for item in search["files"])
    assert not any("ignored.py" in item["path"] for item in search["files"])
    assert any(item["name"] == "AuthRepository" for item in search["symbols"])
    with database.connect() as connection:
        edge_count = connection.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
    assert edge_count >= 1

    second = index_project(database, root)
    assert second.indexed == 0
    assert second.unchanged == 6


def test_changed_and_deleted_files_are_reflected(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    index_project(database, root)

    target = root / "src" / "auth" / "repository.py"
    target.write_text("class SessionRepository:\n    pass\n", encoding="utf-8")
    (root / "tests" / "test_auth.py").unlink()
    result = index_project(database, root)

    assert result.indexed == 1
    assert result.deleted == 1
    search = search_code(database, root, "SessionRepository")
    assert any("repository.py" in item["path"] for item in search["files"])
    assert not any("test_auth.py" in item["path"] for item in search["files"])


def test_project_and_global_memories_are_recalled(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    remember(database, "Use dependency injection for authentication services.", root=root, category="decision")
    remember(database, "Prefer small, focused pull requests.", category="workflow")

    results = search_memories(database, "authentication dependency injection", root)
    assert len(results) == 1
    assert results[0]["category"] == "decision"

    results = search_memories(database, "pull requests", root)
    assert len(results) == 1
    assert results[0]["category"] == "workflow"


def test_context_pack_is_compact_and_serializable(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    index_project(database, root)
    remember(database, "AuthRepository owns the authentication persistence boundary.", root=root)

    context = get_context(database, root, "authentication repository", max_tokens=1000)
    assert context["project"] == "sample-app"
    assert context["files"]
    assert context["memories"]
    assert "estimated_tokens" in context["limits"]
    json.dumps(context)


def test_database_is_shared_between_project_roots(tmp_path: Path):
    first = make_project(tmp_path)
    second = tmp_path / "another-app"
    second.mkdir()
    database = Database(tmp_path / "shared.sqlite3")

    database.register_project(first)
    database.register_project(second)
    assert len(database.list_projects()) == 2


def test_context_reports_truncation_when_results_are_dropped(tmp_path: Path):
    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    index_project(database, root)
    remember(database, "authentication " + ("important design context " * 150), root=root)

    context = get_context(database, root, "authentication", max_tokens=1, limit=8)
    assert context["limits"]["truncated"] is True
    assert context["limits"]["estimated_tokens"] >= 1


def test_watcher_detects_file_changes_and_deletions(tmp_path: Path):
    from amom.watcher import refresh_if_changed

    root = make_project(tmp_path)
    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    snapshot, indexed = refresh_if_changed(database, root)
    assert indexed is not None
    unchanged, indexed = refresh_if_changed(database, root, snapshot)
    assert indexed is None

    target = root / "src" / "auth" / "repository.py"
    target.write_text("class UpdatedAuthRepository:\n    pass\n", encoding="utf-8")
    changed, indexed = refresh_if_changed(database, root, unchanged)
    assert indexed is not None
    assert changed != unchanged

    target.unlink()
    deleted, indexed = refresh_if_changed(database, root, changed)
    assert indexed is not None
    assert deleted != changed
    with database.connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM files WHERE path=?", ("src/auth/repository.py",)
        ).fetchone()[0]
    assert count == 0


def test_nested_gitignore_rules_are_applied(tmp_path: Path):
    root = tmp_path / "nested-app"
    nested = root / "packages" / "mobile"
    nested.mkdir(parents=True)
    (root / ".gitignore").write_text("root-secret.py\n", encoding="utf-8")
    (nested / ".gitignore").write_text("generated/\n", encoding="utf-8")
    (root / "root-secret.py").write_text("SECRET = True\n", encoding="utf-8")
    (nested / "keep.py").write_text("class MobileApp: pass\n", encoding="utf-8")
    (nested / "generated").mkdir()
    (nested / "generated" / "build.py").write_text("class Generated: pass\n", encoding="utf-8")

    database = Database(tmp_path / "memory.sqlite3")
    database.register_project(root)
    result = index_project(database, root)

    assert result.indexed == 3  # root and nested .gitignore files plus keep.py
    search = search_code(database, root, "MobileApp")
    assert any(item["path"] == "packages/mobile/keep.py" for item in search["files"])
    assert not any("generated" in item["path"] for item in search["files"])
    assert not any("root-secret.py" in item["path"] for item in search["files"])
