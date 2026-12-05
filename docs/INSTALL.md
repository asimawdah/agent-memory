# Installation and agent setup

Amom is a Python package with three surfaces: a library, a CLI, and an MCP
server. The library and CLI work without the MCP dependency. Agent integration
requires the `mcp` extra.

## Requirements

- Python 3.11 or newer
- SQLite compiled with FTS5 (standard in CPython builds)
- An MCP-compatible client for the agent workflow
- `uv`, `pipx`, or `pip` for installation

Verify FTS5 support at any time:

```bash
python -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE t USING fts5(x)'); print('FTS5 OK')"
```

## Install the package

With `uv` (recommended):

```bash
uv tool install "amom[mcp]"
```

With `pipx`:

```bash
pipx install "amom[mcp]"
```

With `pip` in the active environment:

```bash
python -m pip install "amom[mcp]"
```

From the current source checkout:

```bash
uv tool install "amom[mcp] @ git+https://github.com/asimawdah/amom.git"
```

For development installs, see [CONTRIBUTING.md](CONTRIBUTING.md).

Check the installation:

```bash
amom --version
amom doctor
```

`amom doctor` reports the Python version, database path and permissions, SQLite
FTS5 support, whether the MCP extra is importable, the server command that the
installer would write, and the configuration state of every supported agent.

## Configure agents

```bash
amom install
```

By default Amom detects installed clients (`amom`/`claude`/`codex`/... on
`PATH`, or an existing configuration file) and writes one `amom` MCP server
entry to each detected client's **user-level** configuration. It does not write
a `--root`, so each client passes its own workspace to Amom.

| Option | Effect |
| --- | --- |
| `amom install --list` | Show detected and configured agents without changing files. |
| `amom install --all` | Configure every supported agent, even undetected ones. |
| `amom install --agent cursor --agent codex` | Configure specific agents. Repeat the flag. |
| `amom install --force` | Configure selected agents even if detection fails. |
| `amom install --dry-run` | Report intended changes and write nothing. |
| `amom install --native` | Prefer the client's native CLI (`claude mcp add`, `codex mcp add`, ...) and fall back to file merging. |
| `amom install --no-instructions` | Configure MCP only; skip the global instruction block. |
| `amom install --server-command "..."` | Override the command clients launch. |

The installer merges into existing configuration instead of replacing it. It
preserves unrelated servers and settings, supports JSON, JSONC, and TOML
formats, creates a one-time `<config>.amom.bak` backup, and replaces files
atomically. JSONC comments are not preserved: the file is parsed and written
back as normalized JSON. Restart or reload each client after the change.

### Server command resolution

The command written to agent configurations is chosen in this order:

1. `--server-command`
2. `AMOM_SERVER_COMMAND` (parsed like a shell command)
3. the absolute path of `amom` on `PATH`, followed by `mcp`
4. `sys.executable -m amom mcp`

The absolute `amom` path is normally the right choice. GUI applications often
do not inherit the shell `PATH`, so a command that works in a terminal may fail
inside an editor. If that happens, find the path and install with it explicitly:

```bash
command -v amom
amom install --server-command "/home/you/.local/bin/amom mcp"
```

For an ephemeral `uvx` setup, keep the package and command together:

```bash
AMOM_SERVER_COMMAND='uvx --from amom[mcp]@git+https://github.com/asimawdah/amom.git amom mcp' amom install
```

`uvx` must remain available to the client for that command to work. A tool
install is usually more predictable.

### Ephemeral installation with `uvx`

If you do not want a persistent tool install, every client can launch Amom from
GitHub. The configuration shape is the same; only the command changes:

```json
{
  "command": "uvx",
  "args": [
    "--from",
    "amom[mcp] @ git+https://github.com/asimawdah/amom.git",
    "amom",
    "mcp"
  ]
}
```

Use this as the `--server-command` value:

```bash
amom install --server-command "uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp"
```

The first launch downloads the package and its dependencies, so the initial MCP
startup is slower and requires network access.

## Supported agents

Paths below are for Linux. macOS and Windows use the platform equivalents for
VS Code's user directory; the per-client dot-directories are generally the same
under the user's home directory.

| Agent | ID | User-level MCP configuration | Instruction file |
| --- | --- | --- | --- |
| Claude Code | `claude-code` | `~/.claude.json` (`mcpServers`) | `~/.claude/CLAUDE.md` |
| OpenAI Codex CLI | `codex` | `~/.codex/config.toml` (`[mcp_servers.amom]`) | `~/.codex/AGENTS.md` |
| Gemini CLI | `gemini` | `~/.gemini/settings.json` (`mcpServers`) | `~/.gemini/GEMINI.md` |
| OpenCode | `opencode` | `~/.config/opencode/opencode.jsonc` or `.json` (`mcp.servers`) | `~/.config/opencode/AGENTS.md` |
| Cursor | `cursor` | `~/.cursor/mcp.json` (`mcpServers`) | `~/.cursor/rules/amom.mdc` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/mcp_config.json` (`mcpServers`) | none |
| Cline | `cline` | VS Code `globalStorage/saoudrizwan.claude-dev/settings/cline_mcp_settings.json` | none |
| Roo Code | `roo-code` | VS Code `globalStorage/rooveterinaryinc.roo-cline/settings/cline_mcp_settings.json` | none |
| Kilo Code | `kilo-code` | VS Code `globalStorage/kilocode.kilo-code/settings/cline_mcp_settings.json` | none |
| Continue | `continue` | `~/.continue/config.json` (`experimental.modelContextProtocolServers`) | none |
| Zed | `zed` | `~/.config/zed/settings.json` (`context_servers`) | none |
| VS Code / Copilot | `vscode` | VS Code user `mcp.json` (`servers`) | none |
| Qwen Code | `qwen` | `~/.qwen/settings.json` (`mcpServers`) | `~/.qwen/QWEN.md` |
| Amazon Q Developer | `amazon-q` | `~/.aws/amazonq/mcp.json` (`mcpServers`) | none |
| Kiro | `kiro` | `~/.kiro/settings/mcp.json` (`mcpServers`) | none |
| Factory Droid | `droid` | `~/.factory/mcp.json` (`mcpServers`) | none |
| Crush | `crush` | `~/.config/crush/crush.json` (`mcp`) | none |
| Trae | `trae` | `~/.trae/mcp.json` (`mcpServers`) | none |

OpenCode legacy configurations that store servers directly under `mcp` are
preserved; new files use `mcp.servers`. Continue's newer YAML configuration is
not merged automatically: add the server manually or move the relevant settings
to `config.json`.

## Manual configuration

Use the format that matches your client. Replace `/absolute/path/to/amom` with
the output of `command -v amom`. Do not add `--root` for a global install.

### Generic JSON (`mcpServers`)

Most clients, including Claude Code, Gemini CLI, Cursor, Windsurf, Qwen Code,
Amazon Q, Kiro, Factory Droid, and Trae:

```json
{
  "mcpServers": {
    "amom": {
      "command": "/absolute/path/to/amom",
      "args": ["mcp"]
    }
  }
}
```

### Cline, Roo Code, and Kilo Code

```json
{
  "mcpServers": {
    "amom": {
      "command": "/absolute/path/to/amom",
      "args": ["mcp"],
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

### OpenAI Codex CLI

```toml
[mcp_servers.amom]
command = "/absolute/path/to/amom"
args = ["mcp"]
```

### OpenCode

```jsonc
{
  "mcp": {
    "servers": {
      "amom": {
        "type": "local",
        "command": ["/absolute/path/to/amom", "mcp"]
      }
    }
  }
}
```

### Zed

```json
{
  "context_servers": {
    "amom": {
      "command": {
        "path": "/absolute/path/to/amom",
        "args": ["mcp"]
      },
      "settings": {}
    }
  }
}
```

### VS Code / GitHub Copilot

```json
{
  "servers": {
    "amom": {
      "type": "stdio",
      "command": "/absolute/path/to/amom",
      "args": ["mcp"]
    }
  }
}
```

### Continue

```json
{
  "experimental": {
    "modelContextProtocolServers": [
      {
        "name": "amom",
        "transport": {
          "type": "stdio",
          "command": "/absolute/path/to/amom",
          "args": ["mcp"]
        }
      }
    ]
  }
}
```

### Crush

```json
{
  "mcp": {
    "amom": {
      "type": "stdio",
      "command": "/absolute/path/to/amom",
      "args": ["mcp"]
    }
  }
}
```

### Other MCP clients

Any client that supports standard input/output MCP servers can launch
`amom mcp` with no arguments. For a per-project configuration, point the server
at the checkout instead:

```json
{
  "command": "/absolute/path/to/amom",
  "args": ["mcp", "--root", "/absolute/path/to/checkout"]
}
```

Only do that when the configuration itself is project-local. A user-level entry
should stay rootless so one server follows every workspace.

## Verify the integration

1. Restart or reload the client.
2. Open a project checkout.
3. Ask the agent to call `memory_begin_task` with a short task description.
4. Check that the response has `shared_workspace: false` and a `project_root`
   that matches the checkout.

If the response reports the shared workspace, see
[Troubleshooting](TROUBLESHOOTING.md#the-agent-reports-the-shared-workspace).

## Upgrade

```bash
uv tool upgrade amom
# or
pipx upgrade amom
# or
python -m pip install --upgrade "amom[mcp]"
```

Database migrations run automatically when Amom opens an older database. Back
up the database before upgrading across major versions if the data matters to
you:

```bash
amom doctor   # prints the database path
cp ~/.local/share/amom/database/amom.sqlite3 ~/amom-backup.sqlite3
```

## Uninstall an agent configuration

```bash
amom uninstall                          # all supported agents
amom uninstall --agent cursor           # one agent
amom uninstall --dry-run                # report without writing
amom install --list                     # confirm removal
```

`uninstall` removes only the `amom` server entry and the marked instruction
block. Other servers and settings are preserved. Then remove the package:

```bash
uv tool uninstall amom
# or
pipx uninstall amom
```

The database is not removed automatically. Delete it only if you no longer want
the saved project history and memories.

## Next steps

- [CLI reference](CLI.md)
- [MCP tool reference](MCP_TOOLS.md)
- [Configuration](CONFIGURATION.md)
- [Token efficiency](TOKEN_EFFICIENCY.md)
