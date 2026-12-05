from __future__ import annotations

import json
from pathlib import Path

import pytest

from amom.installer import (
    AMOM_MARKER_BEGIN,
    AMOM_MARKER_END,
    agent_specs,
    agent_status,
    doctor,
    install_agents,
    load_json_config,
    remove_instructions,
    resolve_server_command,
    spec_by_id,
    uninstall_agents,
    write_instructions,
)

COMMAND = ["/usr/local/bin/amom", "mcp"]


def test_install_json_preserves_existing_servers_and_creates_a_backup(tmp_path: Path):
    home = tmp_path / "home"
    config_path = home / ".cursor" / "mcp.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps({"mcpServers": {"other": {"command": "other-server"}}}),
        encoding="utf-8",
    )

    report = install_agents(
        home=home,
        agents=["cursor"],
        command=COMMAND,
        force=True,
    )

    assert report["failed"] == []
    assert report["configured"][0]["id"] == "cursor"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["mcpServers"]["other"] == {"command": "other-server"}
    assert config["mcpServers"]["amom"] == {
        "command": "/usr/local/bin/amom",
        "args": ["mcp"],
    }
    assert config_path.with_name("mcp.json.amom.bak").exists()
    assert (home / ".cursor" / "rules" / "amom.mdc").exists()


def test_uninstall_removes_only_amom_and_keeps_other_settings(tmp_path: Path):
    home = tmp_path / "home"
    config_path = home / ".cursor" / "mcp.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps({"mcpServers": {"other": {"command": "other-server"}}}),
        encoding="utf-8",
    )
    install_agents(home=home, agents=["cursor"], command=COMMAND, force=True)

    report = uninstall_agents(home=home, agents=["cursor"])

    assert [item["id"] for item in report["removed"]] == ["cursor"]
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["mcpServers"] == {"other": {"command": "other-server"}}
    assert not (home / ".cursor" / "rules" / "amom.mdc").exists()


def test_install_dry_run_never_writes(tmp_path: Path):
    home = tmp_path / "home"
    report = install_agents(
        home=home,
        agents=["cursor"],
        command=COMMAND,
        dry_run=True,
        force=True,
    )

    assert report["configured"][0]["status"] == "would-configure"
    assert not (home / ".cursor" / "mcp.json").exists()
    assert not (home / ".cursor" / "rules" / "amom.mdc").exists()


def test_opencode_jsonc_nested_servers_are_detected_and_merged(tmp_path: Path):
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_text(
        """{
  // Existing MCP servers live under mcp.servers in this install.
  "mcp": {
    "servers": {
      "other": {"type": "local", "command": ["other"]},
    },
  },
}
""",
        encoding="utf-8",
    )

    report = install_agents(
        home=home, agents=["opencode"], command=COMMAND, force=True
    )

    assert report["failed"] == []
    config = load_json_config(path)
    assert config["mcp"]["servers"]["other"]["command"] == ["other"]
    assert config["mcp"]["servers"]["amom"] == {
        "type": "local",
        "command": ["/usr/local/bin/amom", "mcp"],
    }


def test_opencode_direct_mcp_map_is_supported(tmp_path: Path):
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"mcp": {"other": {"type": "local", "command": ["other"]}}}),
        encoding="utf-8",
    )

    install_agents(home=home, agents=["opencode"], command=COMMAND, force=True)

    config = load_json_config(path)
    assert "amom" in config["mcp"]
    assert "servers" not in config["mcp"]


def test_opencode_fresh_config_uses_current_servers_shape(tmp_path: Path):
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_text('{\n  // no MCP servers yet\n  "theme": "dark"\n}\n', encoding="utf-8")

    install_agents(home=home, agents=["opencode"], command=COMMAND, force=True)

    config = load_json_config(path)
    assert config["theme"] == "dark"
    assert config["mcp"]["servers"]["amom"] == {
        "type": "local",
        "command": ["/usr/local/bin/amom", "mcp"],
    }
    assert "amom" not in config["mcp"]


def test_codex_toml_is_merged_and_removed_without_losing_other_sections(
    tmp_path: Path,
):
    home = tmp_path / "home"
    path = home / ".codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        'model = "gpt"\n\n[mcp_servers.other]\ncommand = "other"\n',
        encoding="utf-8",
    )

    install_agents(home=home, agents=["codex"], command=COMMAND, force=True)

    text = path.read_text(encoding="utf-8")
    assert 'model = "gpt"' in text
    assert "[mcp_servers.other]" in text
    assert "[mcp_servers.amom]" in text
    assert 'command = "/usr/local/bin/amom"' in text
    assert 'args = ["mcp"]' in text
    assert next(
        item for item in agent_status(home) if item["id"] == "codex"
    )["configured"] is True

    uninstall_agents(home=home, agents=["codex"])
    text = path.read_text(encoding="utf-8")
    assert "[mcp_servers.amom]" not in text
    assert "[mcp_servers.other]" in text


def test_instruction_blocks_are_added_replaced_and_removed(tmp_path: Path):
    path = tmp_path / "AGENTS.md"
    path.write_text("Existing project rules.\n", encoding="utf-8")

    write_instructions(path)
    first = path.read_text(encoding="utf-8")
    assert first.count(AMOM_MARKER_BEGIN) == 1
    assert first.count(AMOM_MARKER_END) == 1
    assert "Existing project rules." in first

    write_instructions(path)
    second = path.read_text(encoding="utf-8")
    assert second.count(AMOM_MARKER_BEGIN) == 1
    assert second == first

    assert remove_instructions(path) is True
    assert AMOM_MARKER_BEGIN not in path.read_text(encoding="utf-8")
    assert "Existing project rules." in path.read_text(encoding="utf-8")
    assert remove_instructions(path) is False


def test_mdc_instruction_file_gets_frontmatter(tmp_path: Path):
    path = tmp_path / "amom.mdc"
    write_instructions(path)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "alwaysApply: true" in text
    assert AMOM_MARKER_BEGIN in text


def test_install_skips_agents_that_are_not_detected(tmp_path: Path):
    home = tmp_path / "home"
    report = install_agents(home=home, agents=["cline"], command=COMMAND)
    assert report["configured"] == []
    assert [item["id"] for item in report["skipped"]] == ["cline"]


def test_unknown_agent_is_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="Unknown agent"):
        install_agents(home=tmp_path / "home", agents=["does-not-exist"])


def test_special_json_client_formats_are_merged(tmp_path: Path):
    home = tmp_path / "home"

    zed_path = spec_by_id("zed", home).paths[0]
    zed_path.parent.mkdir(parents=True)
    zed_path.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")

    vscode_path = spec_by_id("vscode", home).paths[0]
    vscode_path.parent.mkdir(parents=True)
    vscode_path.write_text(json.dumps({"inputs": []}), encoding="utf-8")

    crush_path = spec_by_id("crush", home).paths[0]
    crush_path.parent.mkdir(parents=True)
    crush_path.write_text(json.dumps({"options": {"debug": False}}), encoding="utf-8")

    for agent in ("zed", "vscode", "crush"):
        report = install_agents(
            home=home, agents=[agent], command=COMMAND, force=True
        )
        assert report["failed"] == []

    zed = load_json_config(zed_path)
    assert zed["theme"] == "dark"
    assert zed["context_servers"]["amom"] == {
        "command": {"path": "/usr/local/bin/amom", "args": ["mcp"]},
        "settings": {},
    }

    vscode = load_json_config(vscode_path)
    assert vscode["inputs"] == []
    assert vscode["servers"]["amom"] == {
        "type": "stdio",
        "command": "/usr/local/bin/amom",
        "args": ["mcp"],
    }

    crush = load_json_config(crush_path)
    assert crush["options"] == {"debug": False}
    assert crush["mcp"]["amom"] == {
        "type": "stdio",
        "command": "/usr/local/bin/amom",
        "args": ["mcp"],
    }


def test_cline_settings_include_required_flags(tmp_path: Path):
    home = tmp_path / "home"
    path = spec_by_id("cline", home).paths[0]
    path.parent.mkdir(parents=True)

    install_agents(home=home, agents=["cline"], command=COMMAND, force=True)

    config = load_json_config(path)
    assert config["mcpServers"]["amom"] == {
        "command": "/usr/local/bin/amom",
        "args": ["mcp"],
        "disabled": False,
        "autoApprove": [],
    }


def test_continue_uses_the_experimental_transport_list(tmp_path: Path):
    home = tmp_path / "home"
    path = home / ".continue" / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "models": [{"title": "local"}],
                "experimental": {
                    "modelContextProtocolServers": [
                        {
                            "name": "other",
                            "transport": {"type": "stdio", "command": "other", "args": []},
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )

    install_agents(home=home, agents=["continue"], command=COMMAND, force=True)

    config = load_json_config(path)
    assert config["models"] == [{"title": "local"}]
    servers = config["experimental"]["modelContextProtocolServers"]
    assert [server["name"] for server in servers] == ["other", "amom"]
    assert servers[1] == {
        "name": "amom",
        "transport": {
            "type": "stdio",
            "command": "/usr/local/bin/amom",
            "args": ["mcp"],
        },
    }

    uninstall_agents(home=home, agents=["continue"])
    config = load_json_config(path)
    servers = config["experimental"]["modelContextProtocolServers"]
    assert [server["name"] for server in servers] == ["other"]


def test_invalid_toml_is_refused_without_modifying_the_file(tmp_path: Path):
    home = tmp_path / "home"
    path = spec_by_id("codex", home).paths[0]
    path.parent.mkdir(parents=True)
    original = "[broken\n"
    path.write_text(original, encoding="utf-8")

    report = install_agents(home=home, agents=["codex"], command=COMMAND, force=True)

    assert report["configured"] == []
    assert len(report["failed"]) == 1
    assert "TOML" in report["failed"][0]["error"]
    assert path.read_text(encoding="utf-8") == original


def test_agent_specs_cover_major_cli_agents():
    ids = {spec.id for spec in agent_specs(Path("/tmp/example-home"))}
    assert {
        "claude-code",
        "codex",
        "gemini",
        "opencode",
        "cursor",
        "windsurf",
        "cline",
        "roo-code",
        "kilo-code",
        "continue",
        "zed",
        "vscode",
        "qwen",
        "amazon-q",
        "kiro",
        "droid",
        "crush",
        "trae",
    } == ids
    assert spec_by_id("codex", Path("/tmp/example-home")).format == "toml-codex"


def test_server_command_can_be_overridden(monkeypatch):
    assert resolve_server_command("uvx --from amom amom mcp") == [
        "uvx",
        "--from",
        "amom",
        "amom",
        "mcp",
    ]
    monkeypatch.setenv("AMOM_SERVER_COMMAND", "/opt/amom mcp")
    assert resolve_server_command() == ["/opt/amom", "mcp"]


def test_doctor_reports_environment_without_crashing(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AMOM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AMOM_DB", str(tmp_path / "amom.sqlite3"))
    report = doctor()
    assert report["version"]
    assert "database" in report
    assert "agents" in report
    assert isinstance(report["warnings"], list)
    assert report["sqlite_fts5"] is True
