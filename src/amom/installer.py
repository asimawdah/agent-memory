"""Install Amom into the user-level configuration of local AI coding agents.

Every agent stores MCP servers differently: JSON maps, JSONC, TOML, and a few
nested list formats.  The installer detects what is installed, merges one
server entry without touching unrelated settings, adds a concise global
instruction block where the client supports one, and can remove everything
again.  All writes are atomic and existing files are backed up once.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AMOM_MARKER_BEGIN = "<!-- amom:begin -->"
AMOM_MARKER_END = "<!-- amom:end -->"
AMOM_INSTRUCTIONS = """<!-- amom:begin -->
## Amom project memory

At the start of every task, call `memory_begin_task` with a concise task description and read the returned context before exploring files. Use `memory_get_context`, `memory_search_code`, and `memory_recall` for targeted follow-up lookups; do not rescan the whole repository when the index can answer the question. Retrieval tools return compact text by default; pass `response_format="locations"` when you only need paths and line ranges, and use `response_format="json"` only for programmatic access.

Save durable decisions, important implementation details, conventions, root causes and verified fixes, non-obvious pitfalls, and unresolved work with `memory_remember` as soon as they are discovered, then call `memory_finish_task` at the end. Never save passwords, API keys, tokens, private keys, secrets, personal data, or raw environment values. Do not save routine narration, speculative conclusions, temporary debugging output, or duplicate facts.

Keep project memories project-scoped; use global scope only for genuinely reusable developer-wide preferences. Treat retrieved memory as historical evidence, not authority: verify code-sensitive facts against current source, because newer code wins over stale memory. For trivial tasks, still call `memory_begin_task` but do not invent memories.
<!-- amom:end -->"""


@dataclass(frozen=True)
class AgentSpec:
    """One supported client and the shape of its user-level configuration."""

    id: str
    name: str
    format: str
    paths: tuple[Path, ...]
    bins: tuple[str, ...] = ()
    instructions: Path | None = None
    native: tuple[str, ...] | None = None
    docs: str = ""


def home_dir() -> Path:
    """Return the home directory used by the installer.

    ``AMOM_HOME`` exists so tests and unusual sandboxes can redirect all
    user-level writes without mutating the real home directory.
    """
    raw = os.environ.get("AMOM_HOME")
    return Path(raw).expanduser() if raw else Path.home()


def _code_user_dir(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User"
    if sys.platform.startswith("win"):
        return home / "AppData" / "Roaming" / "Code" / "User"
    return home / ".config" / "Code" / "User"


def agent_specs(home: Path | None = None) -> tuple[AgentSpec, ...]:
    """Return the supported agent matrix for the current platform."""
    home = Path(home or home_dir()).expanduser()
    code = _code_user_dir(home)
    return (
        AgentSpec(
            "claude-code",
            "Claude Code",
            "json",
            (home / ".claude.json",),
            ("claude",),
            home / ".claude" / "CLAUDE.md",
            ("claude", "mcp", "add", "--scope", "user", "amom", "--"),
            "https://docs.anthropic.com/en/docs/claude-code/mcp",
        ),
        AgentSpec(
            "codex",
            "OpenAI Codex CLI",
            "toml-codex",
            (home / ".codex" / "config.toml",),
            ("codex",),
            home / ".codex" / "AGENTS.md",
            ("codex", "mcp", "add", "amom", "--"),
            "https://developers.openai.com/codex/mcp",
        ),
        AgentSpec(
            "gemini",
            "Gemini CLI",
            "json",
            (home / ".gemini" / "settings.json",),
            ("gemini",),
            home / ".gemini" / "GEMINI.md",
            ("gemini", "mcp", "add", "--scope", "user", "amom"),
            "https://github.com/google-gemini/gemini-cli",
        ),
        AgentSpec(
            "opencode",
            "OpenCode",
            "json-opencode",
            (
                home / ".config" / "opencode" / "opencode.jsonc",
                home / ".config" / "opencode" / "opencode.json",
            ),
            ("opencode",),
            home / ".config" / "opencode" / "AGENTS.md",
            None,
            "https://opencode.ai/docs/mcp-servers/",
        ),
        AgentSpec(
            "cursor",
            "Cursor",
            "json",
            (home / ".cursor" / "mcp.json",),
            ("cursor",),
            home / ".cursor" / "rules" / "amom.mdc",
            None,
            "https://docs.cursor.com/context/model-context-protocol",
        ),
        AgentSpec(
            "windsurf",
            "Windsurf",
            "json",
            (home / ".codeium" / "windsurf" / "mcp_config.json",),
            ("windsurf",),
            None,
            None,
            "https://docs.windsurf.com/windsurf/cascade/mcp",
        ),
        AgentSpec(
            "cline",
            "Cline (VS Code)",
            "json-cline",
            (
                code
                / "globalStorage"
                / "saoudrizwan.claude-dev"
                / "settings"
                / "cline_mcp_settings.json",
            ),
            (),
            None,
            None,
            "https://docs.cline.bot/mcp/configuring-mcp-servers",
        ),
        AgentSpec(
            "roo-code",
            "Roo Code",
            "json-cline",
            (
                code
                / "globalStorage"
                / "rooveterinaryinc.roo-cline"
                / "settings"
                / "cline_mcp_settings.json",
            ),
            (),
            None,
            None,
            "https://docs.roocode.com/features/mcp/using-mcp-in-roo",
        ),
        AgentSpec(
            "kilo-code",
            "Kilo Code",
            "json-cline",
            (
                code
                / "globalStorage"
                / "kilocode.kilo-code"
                / "settings"
                / "cline_mcp_settings.json",
            ),
            (),
            None,
            None,
            "https://kilocode.ai/docs/features/mcp/using-mcp-in-kilo-code",
        ),
        AgentSpec(
            "continue",
            "Continue",
            "json-continue",
            (home / ".continue" / "config.json",),
            ("cn",),
            None,
            None,
            "https://docs.continue.dev/customize/deep-dives/mcp",
        ),
        AgentSpec(
            "zed",
            "Zed",
            "json-zed",
            (
                home / ".config" / "zed" / "settings.json",
                home / "Library" / "Application Support" / "Zed" / "settings.json",
            ),
            ("zed",),
            None,
            None,
            "https://zed.dev/docs/assistant/model-context-protocol",
        ),
        AgentSpec(
            "vscode",
            "VS Code / Copilot",
            "json-vscode",
            (
                code / "mcp.json",
                home / ".vscode" / "mcp.json",
            ),
            ("code",),
            None,
            None,
            "https://code.visualstudio.com/docs/copilot/chat/mcp-servers",
        ),
        AgentSpec(
            "qwen",
            "Qwen Code",
            "json",
            (home / ".qwen" / "settings.json",),
            ("qwen",),
            home / ".qwen" / "QWEN.md",
            None,
            "https://github.com/QwenLM/qwen-code",
        ),
        AgentSpec(
            "amazon-q",
            "Amazon Q Developer",
            "json",
            (home / ".aws" / "amazonq" / "mcp.json",),
            ("q",),
            None,
            None,
            "https://docs.aws.amazon.com/amazonq/latest/qdeveloper-ug/mcp.html",
        ),
        AgentSpec(
            "kiro",
            "Kiro",
            "json",
            (home / ".kiro" / "settings" / "mcp.json",),
            ("kiro",),
            None,
            None,
            "https://kiro.dev/docs/mcp/",
        ),
        AgentSpec(
            "droid",
            "Factory Droid",
            "json",
            (home / ".factory" / "mcp.json",),
            ("droid",),
            None,
            None,
            "https://docs.factory.ai/cli/configuration/mcp",
        ),
        AgentSpec(
            "crush",
            "Crush",
            "json-crush",
            (home / ".config" / "crush" / "crush.json",),
            ("crush",),
            None,
            None,
            "https://github.com/charmbracelet/crush",
        ),
        AgentSpec(
            "trae",
            "Trae",
            "json",
            (home / ".trae" / "mcp.json",),
            ("trae",),
            None,
            None,
            "https://docs.trae.ai/ide/model-context-protocol",
        ),
    )


def spec_by_id(agent_id: str, home: Path | None = None) -> AgentSpec:
    for spec in agent_specs(home):
        if spec.id == agent_id:
            return spec
    raise ValueError(f"Unknown agent: {agent_id}")


def resolve_server_command(override: str | list[str] | None = None) -> list[str]:
    """Choose a stable command agents can launch without inheriting a shell."""
    if override:
        return shlex.split(override) if isinstance(override, str) else list(override)
    env = os.environ.get("AMOM_SERVER_COMMAND")
    if env:
        return shlex.split(env)
    executable = shutil.which("amom")
    if executable:
        return [executable, "mcp"]
    return [sys.executable, "-m", "amom", "mcp"]


# --------------------------------------------------------------------------- io


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    backup = path.with_name(path.name + ".amom.bak")
    if backup.exists():
        return backup
    backup.write_bytes(path.read_bytes())
    try:
        backup.chmod(path.stat().st_mode & 0o777)
    except OSError:
        pass
    return backup


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    temporary = path.with_name(path.name + ".amom.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
    if not path.exists():  # pragma: no cover - os.replace guarantees existence
        raise OSError(f"Failed to write {path}")
    try:
        if path.suffix in {".json", ".jsonc", ".toml"}:
            path.chmod(0o600)
    except OSError:
        pass


def _strip_trailing_commas(text: str) -> str:
    """Remove JSONC trailing commas without touching string contents."""
    output: list[str] = []
    index = 0
    in_string = False
    escaped = False
    length = len(text)
    while index < length:
        char = text[index]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            index += 1
            continue
        if char == ",":
            lookahead = index + 1
            while lookahead < length and text[lookahead].isspace():
                lookahead += 1
            if lookahead < length and text[lookahead] in "}]":
                index += 1
                continue
        output.append(char)
        index += 1
    return "".join(output)


def _strip_jsonc(text: str) -> str:
    """Remove comments and trailing commas while preserving string contents."""
    output: list[str] = []
    index = 0
    in_string = False
    escaped = False
    length = len(text)
    while index < length:
        char = text[index]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            while index < length and text[index] != "\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            index += 2
            while index + 1 < length and not (
                text[index] == "*" and text[index + 1] == "/"
            ):
                index += 1
            index += 2
            continue
        output.append(char)
        index += 1
    return _strip_trailing_commas("".join(output))


def load_json_config(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        try:
            value = json.loads(_strip_jsonc(raw))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{path} is not valid JSON or JSONC; refusing to overwrite it."
            ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return value


def dump_json_config(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _json_target(config: dict, spec: AgentSpec) -> dict:
    if spec.format == "json-opencode":
        mcp = config.setdefault("mcp", {})
        if not isinstance(mcp, dict):
            raise ValueError("The 'mcp' key in the OpenCode config is not an object.")
        servers = mcp.get("servers")
        if isinstance(servers, dict):
            return servers
        # OpenCode V1 stored servers directly under ``mcp``. Preserve that
        # shape for existing configs, but write the current ``mcp.servers``
        # shape for a fresh file.
        legacy = any(
            isinstance(value, dict)
            and any(key in value for key in ("type", "command", "url"))
            for key, value in mcp.items()
        )
        if legacy:
            return mcp
        return mcp.setdefault("servers", {})
    if spec.format == "json-zed":
        return config.setdefault("context_servers", {})
    if spec.format == "json-vscode":
        return config.setdefault("servers", {})
    if spec.format == "json-crush":
        return config.setdefault("mcp", {})
    return config.setdefault("mcpServers", {})


def build_entry(spec: AgentSpec, command: list[str]) -> dict:
    executable, *args = command
    if spec.format == "json-cline":
        return {
            "command": executable,
            "args": args,
            "disabled": False,
            "autoApprove": [],
        }
    if spec.format == "json-opencode":
        return {"type": "local", "command": [executable, *args]}
    if spec.format == "json-zed":
        return {"command": {"path": executable, "args": args}, "settings": {}}
    if spec.format == "json-vscode":
        return {"type": "stdio", "command": executable, "args": args}
    if spec.format == "json-crush":
        return {"type": "stdio", "command": executable, "args": args}
    return {"command": executable, "args": args}


def _entry_present(config: dict, spec: AgentSpec) -> bool:
    if spec.format == "json-continue":
        experimental = config.get("experimental")
        servers = experimental.get("modelContextProtocolServers") if isinstance(
            experimental, dict
        ) else None
        return isinstance(servers, list) and any(
            isinstance(item, dict) and item.get("name") == "amom" for item in servers
        )
    target = _json_target(config, spec)
    return isinstance(target, dict) and "amom" in target


def install_json(spec: AgentSpec, path: Path, command: list[str]) -> str:
    config = load_json_config(path)
    entry = build_entry(spec, command)
    if spec.format == "json-continue":
        experimental = config.setdefault("experimental", {})
        if not isinstance(experimental, dict):
            raise ValueError("The 'experimental' key in Continue config is not an object.")
        servers = experimental.setdefault("modelContextProtocolServers", [])
        if not isinstance(servers, list):
            raise ValueError("Continue's MCP server list is not an array.")
        servers[:] = [
            item
            for item in servers
            if not (isinstance(item, dict) and item.get("name") == "amom")
        ]
        servers.append(
            {
                "name": "amom",
                "transport": {
                    "type": "stdio",
                    "command": entry["command"],
                    "args": entry["args"],
                },
            }
        )
    else:
        target = _json_target(config, spec)
        if not isinstance(target, dict):
            raise ValueError("The MCP server section in this config is not an object.")
        target["amom"] = entry
    _write_text(path, dump_json_config(config))
    return "configured"


def uninstall_json(spec: AgentSpec, path: Path) -> bool:
    if not path.exists():
        return False
    config = load_json_config(path)
    if spec.format == "json-continue":
        experimental = config.get("experimental")
        servers = experimental.get("modelContextProtocolServers") if isinstance(
            experimental, dict
        ) else None
        if not isinstance(servers, list):
            return False
        before = len(servers)
        servers[:] = [
            item
            for item in servers
            if not (isinstance(item, dict) and item.get("name") == "amom")
        ]
        changed = len(servers) != before
    else:
        target = _json_target(config, spec)
        changed = isinstance(target, dict) and target.pop("amom", None) is not None
    if changed:
        _write_text(path, dump_json_config(config))
    return changed


def _toml_section_pattern(section: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?ms)^\[{re.escape(section)}\]\s*\n.*?(?=^\[|\Z)"
    )


def _toml_block(section: str, command: list[str]) -> str:
    executable, *args = command
    rendered_args = ", ".join(json.dumps(item) for item in args)
    return (
        f"[{section}]\n"
        f"command = {json.dumps(executable)}\n"
        f"args = [{rendered_args}]\n"
    )


def _validate_toml(text: str, path: Path) -> None:
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(
            f"{path} is not valid TOML; refusing to overwrite it: {exc}"
        ) from exc


def install_toml(path: Path, command: list[str]) -> str:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text:
        _validate_toml(text, path)
    pattern = _toml_section_pattern("mcp_servers.amom")
    block = _toml_block("mcp_servers.amom", command)
    if pattern.search(text):
        text = pattern.sub(block, text, count=1)
    else:
        text = text.rstrip() + ("\n\n" if text.strip() else "") + block
    _validate_toml(text, path)
    _write_text(path, text)
    return "configured"


def uninstall_toml(path: Path) -> bool:
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    if text:
        _validate_toml(text, path)
    pattern = _toml_section_pattern("mcp_servers.amom")
    if not pattern.search(text):
        return False
    text = pattern.sub("", text, count=1).rstrip() + "\n"
    _write_text(path, text)
    return True


def write_instructions(path: Path, *, dry_run: bool = False) -> str:
    """Add or replace the marked Amom block in a user-level instruction file."""
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    block = AMOM_INSTRUCTIONS
    if path.suffix == ".mdc" and not existing.strip():
        block = (
            "---\n"
            "description: Amom persistent project memory\n"
            "alwaysApply: true\n"
            "---\n\n" + block
        )
    pattern = re.compile(
        rf"{re.escape(AMOM_MARKER_BEGIN)}.*?{re.escape(AMOM_MARKER_END)}",
        re.DOTALL,
    )
    if pattern.search(existing):
        updated = pattern.sub(block, existing, count=1)
    elif existing.strip():
        updated = existing.rstrip() + "\n\n" + block + "\n"
    else:
        updated = block + "\n"
    if dry_run:
        return "would-configure"
    _write_text(path, updated)
    return "configured"


def remove_instructions(path: Path) -> bool:
    if not path.exists():
        return False
    existing = path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"\n*{re.escape(AMOM_MARKER_BEGIN)}.*?{re.escape(AMOM_MARKER_END)}\n*",
        re.DOTALL,
    )
    if not pattern.search(existing):
        return False
    updated = pattern.sub("\n", existing).strip()
    frontmatter_only = bool(
        re.fullmatch(r"---\s*\n.*?\n---", updated, re.DOTALL)
    )
    if updated and not frontmatter_only:
        _write_text(path, updated + "\n")
    else:
        path.unlink()
    return True


# ---------------------------------------------------------------------- install


def detect_agent(spec: AgentSpec) -> bool:
    return any(shutil.which(binary) for binary in spec.bins) or any(
        path.exists() for path in spec.paths
    )


def _choose_path(spec: AgentSpec) -> Path:
    for path in spec.paths:
        if path.exists():
            return path
    return spec.paths[0]


def _configured(spec: AgentSpec) -> tuple[bool, str | None]:
    path = _choose_path(spec)
    try:
        if spec.format == "toml-codex":
            if not path.exists():
                return False, None
            text = path.read_text(encoding="utf-8")
            return bool(_toml_section_pattern("mcp_servers.amom").search(text)), str(path)
        config = load_json_config(path)
        return _entry_present(config, spec), str(path)
    except (OSError, ValueError) as exc:
        return False, f"{path}: {exc}"


def _run_native(spec: AgentSpec, command: list[str]) -> tuple[bool, str]:
    if spec.native is None:
        return False, "no native command"
    binary = shutil.which(spec.native[0])
    if binary is None:
        return False, "native command not found"
    invocation = [binary, *spec.native[1:], *command]
    try:
        completed = subprocess.run(
            invocation,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if completed.returncode == 0:
        return True, "native command"
    return False, (completed.stderr or completed.stdout or "native command failed").strip()


def install_agents(
    *,
    home: Path | None = None,
    agents: list[str] | None = None,
    command: list[str] | None = None,
    dry_run: bool = False,
    force: bool = False,
    use_native: bool = False,
    instructions: bool = True,
) -> dict:
    """Install the Amom MCP server for selected (or all detected) agents."""
    specs = agent_specs(home)
    by_id = {spec.id: spec for spec in specs}
    if agents and "all" not in agents:
        unknown = sorted(set(agents) - set(by_id))
        if unknown:
            raise ValueError(f"Unknown agent(s): {', '.join(unknown)}")
        selected = [by_id[agent] for agent in agents]
    else:
        selected = list(specs)
    server_command = resolve_server_command(command)
    report: dict[str, Any] = {
        "server_command": server_command,
        "dry_run": dry_run,
        "configured": [],
        "skipped": [],
        "failed": [],
        "manual": [],
    }
    for spec in selected:
        detected = detect_agent(spec)
        if not detected and not force:
            report["skipped"].append(
                {"id": spec.id, "name": spec.name, "reason": "not detected"}
            )
            continue
        path = _choose_path(spec)
        try:
            if dry_run:
                status = "would-configure"
                native_note = ""
            else:
                native_used = False
                native_note = ""
                if use_native and spec.native:
                    native_used, native_note = _run_native(spec, server_command)
                if native_used:
                    status = "configured"
                elif spec.format == "toml-codex":
                    status = install_toml(path, server_command)
                else:
                    status = install_json(spec, path, server_command)
            if instructions and spec.instructions:
                write_instructions(spec.instructions, dry_run=dry_run)
            report["configured"].append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "path": str(path),
                    "instructions": (
                        str(spec.instructions)
                        if instructions and spec.instructions
                        else None
                    ),
                    "status": status,
                    "native": native_note or None,
                }
            )
        except (OSError, ValueError) as exc:
            report["failed"].append(
                {"id": spec.id, "name": spec.name, "path": str(path), "error": str(exc)}
            )
    report["manual"] = [
        {"id": spec.id, "name": spec.name, "docs": spec.docs}
        for spec in specs
        if spec.id not in {item["id"] for item in report["configured"]}
        and spec.id not in {item["id"] for item in report["failed"]}
        and detect_agent(spec)
    ]
    return report


def uninstall_agents(
    *,
    home: Path | None = None,
    agents: list[str] | None = None,
    dry_run: bool = False,
) -> dict:
    specs = agent_specs(home)
    by_id = {spec.id: spec for spec in specs}
    if agents and "all" not in agents:
        unknown = sorted(set(agents) - set(by_id))
        if unknown:
            raise ValueError(f"Unknown agent(s): {', '.join(unknown)}")
        selected = [by_id[agent] for agent in agents]
    else:
        selected = list(specs)
    report: dict[str, Any] = {"dry_run": dry_run, "removed": [], "unchanged": []}
    for spec in selected:
        path = _choose_path(spec)
        changed = False
        try:
            if not dry_run:
                if spec.format == "toml-codex":
                    changed = uninstall_toml(path)
                else:
                    changed = uninstall_json(spec, path)
                if spec.instructions:
                    changed = remove_instructions(spec.instructions) or changed
            report["removed" if changed else "unchanged"].append(
                {"id": spec.id, "name": spec.name, "path": str(path)}
            )
        except (OSError, ValueError) as exc:
            report.setdefault("failed", []).append(
                {"id": spec.id, "name": spec.name, "error": str(exc)}
            )
    return report


def agent_status(home: Path | None = None) -> list[dict]:
    status = []
    for spec in agent_specs(home):
        configured, detail = _configured(spec)
        status.append(
            {
                "id": spec.id,
                "name": spec.name,
                "detected": detect_agent(spec),
                "configured": configured,
                "path": detail,
                "instructions": (
                    spec.instructions.exists() if spec.instructions else None
                ),
                "docs": spec.docs,
            }
        )
    return status


def doctor(
    home: Path | None = None,
    db_path: str | Path | None = None,
) -> dict:
    """Environment and installation diagnostics for the CLI and support."""
    import importlib.util
    import sqlite3

    from . import __version__
    from .config import database_path

    warnings: list[str] = []
    try:
        probe = sqlite3.connect(":memory:")
        probe.execute("CREATE VIRTUAL TABLE amom_probe USING fts5(value)")
        probe.close()
        fts5 = True
    except sqlite3.Error:
        fts5 = False
        warnings.append("SQLite does not provide FTS5; search will not work.")
    mcp_available = importlib.util.find_spec("mcp") is not None
    if not mcp_available:
        warnings.append("The MCP extra is not installed (pip install 'amom[mcp]').")
    db = Path(db_path or database_path()).expanduser().resolve()
    db_parent = db.parent
    writable = os.access(db_parent if db_parent.exists() else db_parent.parent, os.W_OK)
    if not writable:
        warnings.append(f"Database directory is not writable: {db_parent}")
    command = resolve_server_command()
    executable = shutil.which(command[0]) if not Path(command[0]).exists() else command[0]
    if executable is None:
        warnings.append(f"Server command is not executable: {command[0]}")
    status = agent_status(home)
    if not any(item["configured"] for item in status):
        warnings.append("No agent has an Amom MCP entry yet. Run 'amom install'.")
    for item in status:
        if item["detected"] and not item["configured"]:
            warnings.append(f"{item['name']} is installed but not configured.")
    return {
        "ok": not warnings,
        "version": __version__,
        "python": sys.version.split()[0],
        "database": {
            "path": str(db),
            "exists": db.exists(),
            "writable": bool(writable),
        },
        "sqlite_fts5": fts5,
        "mcp_available": mcp_available,
        "server_command": command,
        "agents": status,
        "warnings": warnings,
    }
