from __future__ import annotations

import json
from pathlib import Path

from agent_memory.cli import main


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

    code, out, _ = invoke(
        ["index", "--root", str(project), "--db", str(database)], capsys
    )
    assert code == 0
    assert parse(out)["indexed"] == 1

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
