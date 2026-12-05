from __future__ import annotations

import json
from pathlib import Path

from amom.cli import main


def invoke(args: list[str], capsys):
    code = main(args)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def parse(output: str):
    return json.loads(output)


def test_cli_init_index_status_and_projects(tmp_path: Path, capsys):
    project = tmp_path / "cli-project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "app.py").write_text("class CliApp:\n    pass\n", encoding="utf-8")
    database = tmp_path / "db.sqlite3"

    code, out, _ = invoke(
        ["init", "--root", str(project), "--name", "CLI Project", "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out)["project"]["name"] == "CLI Project"

    # ``init`` now indexes and saves a structure snapshot immediately, so a
    # follow-up index is an incremental no-op.
    code, out, _ = invoke(
        ["index", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["indexed"] == 0
    assert parse(out)["unchanged"] >= 1

    code, out, _ = invoke(
        ["status", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    status = parse(out)
    assert status["registered"] is True
    assert status["counts"]["files"] == 1

    code, out, _ = invoke(["projects", "--db", str(database)], capsys)
    assert code == 0
    assert parse(out)["count"] == 1


def test_cli_global_database_option_before_and_after_command(tmp_path: Path, capsys):
    project = tmp_path / "project"
    project.mkdir()
    database = tmp_path / "db.sqlite3"

    code, _, _ = invoke(["--db", str(database), "init", "--root", str(project)], capsys)
    assert code == 0
    code, out, _ = invoke(["projects", "--db", str(database)], capsys)
    assert code == 0
    assert parse(out)["count"] == 1


def test_cli_memory_lifecycle(tmp_path: Path, capsys):
    project = tmp_path / "memory-project"
    project.mkdir()
    database = tmp_path / "db.sqlite3"
    invoke(["init", "--root", str(project), "--db", str(database)], capsys)

    code, out, _ = invoke(
        [
            "remember",
            "Use dependency injection.",
            "--root",
            str(project),
            "--category",
            "decision",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    memory_id = parse(out)["id"]

    code, out, _ = invoke(
        ["recall", "dependency injection", "--root", str(project), "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out)[0]["id"] == memory_id

    code, out, _ = invoke(
        [
            "update",
            str(memory_id),
            "Use constructor injection.",
            "--root",
            str(project),
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert parse(out)["content"] == "Use constructor injection."
    assert parse(out)["category"] == "decision"

    code, out, _ = invoke(
        ["forget", str(memory_id), "--root", str(project), "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out)["deleted"] is True

    code, out, _ = invoke(
        ["recall", "constructor", "--root", str(project), "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out) == []


def test_cli_global_memory_lifecycle(tmp_path: Path, capsys):
    project = tmp_path / "project"
    project.mkdir()
    database = tmp_path / "db.sqlite3"
    invoke(["init", "--root", str(project), "--db", str(database)], capsys)

    code, out, _ = invoke(
        [
            "remember",
            "Always run the full test suite.",
            "--scope",
            "global",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert parse(out)["project_id"] is None
    memory_id = parse(out)["id"]

    code, out, _ = invoke(
        ["update", str(memory_id), "Always run tests before committing.", "--global",
         "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out)["content"] == "Always run tests before committing."

    code, out, _ = invoke(
        ["forget", str(memory_id), "--global", "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["deleted"] is True


def test_cli_reports_errors_without_tracebacks(tmp_path: Path, capsys):
    project = tmp_path / "project"
    project.mkdir()
    database = tmp_path / "db.sqlite3"

    code, out, _ = invoke(
        ["status", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 1
    assert parse(out)["registered"] is False

    code, _, err = invoke(["init", "--root", "/", "--db", str(database)], capsys)
    assert code == 1
    assert "error:" in err


def test_cli_context_and_search(tmp_path: Path, capsys):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "auth.py").write_text(
        "class AuthService:\n    def login(self):\n        pass\n", encoding="utf-8"
    )
    database = tmp_path / "db.sqlite3"
    invoke(["index", "--root", str(project), "--db", str(database)], capsys)

    code, out, _ = invoke(
        ["search", "AuthService", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["files"]

    code, out, _ = invoke(
        [
            "context",
            "AuthService",
            "--root",
            str(project),
            "--max-tokens",
            "500",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert parse(out)["symbols"]


def test_cli_search_context_and_recall_support_token_efficient_formats(
    tmp_path: Path, capsys
):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "auth.py").write_text(
        "class AuthService:\n    def login(self):\n        return 'token'\n",
        encoding="utf-8",
    )
    (project / "README.md").write_text("# Auth demo\n", encoding="utf-8")
    database = tmp_path / "db.sqlite3"
    invoke(["index", "--root", str(project), "--db", str(database)], capsys)
    invoke(
        [
            "remember",
            "AuthService uses short-lived tokens.",
            "--category",
            "decision",
            "--root",
            str(project),
            "--db",
            str(database),
        ],
        capsys,
    )

    code, compact, _ = invoke(
        [
            "search",
            "AuthService",
            "--root",
            str(project),
            "--format",
            "compact",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert compact.startswith("# amom:")
    assert "F src/auth.py:" in compact
    assert "M #" in compact
    assert '"files"' not in compact

    code, locations, _ = invoke(
        [
            "search",
            "AuthService",
            "--root",
            str(project),
            "--format",
            "locations",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert "F src/auth.py:" in locations
    assert "return 'token'" not in locations
    assert len(locations) < len(compact)

    code, context, _ = invoke(
        [
            "context",
            "AuthService",
            "--root",
            str(project),
            "--format",
            "compact",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert context.startswith("# amom:")
    assert "q: AuthService" in context
    assert "entry:" in context

    code, recalled, _ = invoke(
        [
            "recall",
            "tokens",
            "--root",
            str(project),
            "--format",
            "compact",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    assert recalled.startswith("# amom:")
    assert "M #" in recalled
    assert "short-lived tokens" in recalled


def test_cli_search_auto_creates_project_structure_and_history(tmp_path: Path, capsys):
    project = tmp_path / "auto-project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "widget.py").write_text(
        "class WidgetService:\n    def render(self):\n        return 'ok'\n",
        encoding="utf-8",
    )
    database = tmp_path / "db.sqlite3"

    # No init: search must register the checkout, index it, and save its
    # structure and first history entry on its own.
    code, out, _ = invoke(
        ["search", "WidgetService", "--root", str(project), "--db", str(database)],
        capsys,
    )
    assert code == 0
    payload = parse(out)
    assert payload["project_root"] == str(project.resolve())
    assert payload["files"]

    code, out, _ = invoke(
        ["status", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    status = parse(out)
    assert status["registered"] is True
    assert status["counts"]["files"] == 1
    assert status["structure"]["file_count"] == 1

    code, out, _ = invoke(
        ["history", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    history = parse(out)
    kinds = [event["kind"] for event in history["events"]]
    assert "project.registered" in kinds
    assert "index.completed" in kinds
    assert history["runs"]


def test_cli_structure_command_returns_tree_and_entry_points(tmp_path: Path, capsys):
    project = tmp_path / "structured"
    (project / "src").mkdir(parents=True)
    (project / "README.md").write_text("# Demo\n", encoding="utf-8")
    (project / "src" / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    database = tmp_path / "db.sqlite3"

    code, out, _ = invoke(
        ["structure", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    payload = parse(out)
    assert payload["file_count"] == 2
    assert "README.md" in payload["entry_points"]
    assert any("src/main.py" in line for line in payload["tree"])

    code, out, _ = invoke(
        ["structure", "--root", str(project), "--no-tree", "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert "tree" not in parse(out)


def test_cli_init_no_index_registers_without_files(tmp_path: Path, capsys):
    project = tmp_path / "registered-only"
    project.mkdir()
    (project / "app.py").write_text("x = 1\n", encoding="utf-8")
    database = tmp_path / "db.sqlite3"

    code, out, _ = invoke(
        ["init", "--root", str(project), "--no-index", "--db", str(database)],
        capsys,
    )
    assert code == 0
    payload = parse(out)
    assert payload["project"]["indexed_at"] is None
    assert payload["index"] is None

    code, out, _ = invoke(
        ["status", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["counts"]["files"] == 0


def test_cli_prune_is_a_dry_run_by_default_and_can_apply(tmp_path: Path, capsys):
    project = tmp_path / "prune-project"
    project.mkdir()
    database = tmp_path / "db.sqlite3"
    invoke(["init", "--root", str(project), "--db", str(database)], capsys)

    code, out, _ = invoke(
        [
            "remember",
            "Temporary progress note",
            "--root",
            str(project),
            "--category",
            "progress",
            "--db",
            str(database),
        ],
        capsys,
    )
    assert code == 0
    memory_id = parse(out)["id"]

    import sqlite3

    connection = sqlite3.connect(database)
    connection.execute(
        "UPDATE memories SET updated_at = datetime('now', '-120 days') WHERE id=?",
        (memory_id,),
    )
    connection.commit()
    connection.close()

    code, out, _ = invoke(
        ["prune", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["matched"] == 1
    assert parse(out)["deleted"] == 0

    code, out, _ = invoke(
        ["prune", "--root", str(project), "--apply", "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["deleted"] == 1

    code, out, _ = invoke(
        ["recall", "temporary", "--root", str(project), "--db", str(database)],
        capsys,
    )
    assert code == 0
    assert parse(out) == []


def test_cli_install_refuses_without_the_mcp_extra(tmp_path: Path, capsys, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("AMOM_HOME", str(home))
    monkeypatch.delenv("AMOM_SERVER_COMMAND", raising=False)
    monkeypatch.setattr("amom.cli.importlib.util.find_spec", lambda _name: None)

    code, out, err = invoke(
        ["install", "--agent", "cursor", "--force", "--no-instructions"], capsys
    )

    assert code == 2
    assert out == ""
    assert "MCP support is not installed" in err
    assert not (home / ".cursor" / "mcp.json").exists()


def test_cli_install_uninstall_and_doctor_use_amom_home(tmp_path: Path, capsys, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("AMOM_HOME", str(home))
    monkeypatch.setenv("AMOM_DB", str(tmp_path / "doctor.sqlite3"))

    code, out, _ = invoke(
        [
            "install",
            "--agent",
            "cursor",
            "--force",
            "--no-instructions",
            "--server-command",
            "/usr/local/bin/amom mcp",
        ],
        capsys,
    )
    assert code == 0
    report = parse(out)
    assert report["configured"][0]["id"] == "cursor"
    config = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert config["mcpServers"]["amom"]["command"] == "/usr/local/bin/amom"

    code, out, _ = invoke(["doctor"], capsys)
    assert code == 0
    assert parse(out)["version"]

    explicit_database = tmp_path / "explicit-doctor.sqlite3"
    code, out, _ = invoke(["doctor", "--db", str(explicit_database)], capsys)
    assert code == 0
    assert parse(out)["database"]["path"] == str(explicit_database.resolve())

    code, out, _ = invoke(["uninstall", "--agent", "cursor"], capsys)
    assert code == 0
    config = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert "amom" not in config.get("mcpServers", {})
