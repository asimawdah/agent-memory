# Amom

**One local brain. Every AI agent. Every project.**

Amom is a local-first persistent memory and code intelligence engine for AI coding agents. It gives connected agents one shared local SQLite knowledge base, so they can retrieve project context at task start and save durable learnings at task completion.

> Early development: the storage, incremental indexing, retrieval, and MCP foundations are available. Language-aware parsing and retrieval quality are still evolving.

## Core idea: the agent owns its memory

The developer should not need to run memory commands during normal work. After one-time setup, the connected agent is responsible for:

- **Before work:** call `memory_begin_task` to retrieve relevant context from the automatically maintained project index.
- **During work:** search existing memories and indexed code instead of repeatedly scanning the repository.
- **After work:** call `memory_finish_task` to preserve durable decisions, discoveries, pitfalls, and unresolved work.
- **When needed:** immediately save important decisions through `memory_remember`.

Amom does not make an agent automatically remember without integration. The agent must be connected through MCP and instructed through its native project rules. The included setup prompt performs this one-time integration.

## Install through your AI agent (recommended)

**Copy this short prompt and send it to your AI agent** while it is open in the project you want to connect:

```text
Set up Amom for this project by following https://github.com/asimawdah/amom/blob/main/docs/AGENT_SETUP_PROMPT.md
```

The setup guide includes native MCP installation commands for Claude Code, OpenAI Codex CLI, Gemini CLI, and OpenCode, plus configuration examples for Cursor and other MCP-compatible agents. The agent should choose the correct method, preserve existing settings, and add the project instructions that make memory retrieval and saving automatic.

For manual MCP setup, run the matching command from the project directory:

| Agent | Install command |
|---|---|
| Claude Code | `claude mcp add --scope project amom -- uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp --root "$PWD"` |
| OpenAI Codex CLI | `codex mcp add amom -- uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp --root "$PWD"` |
| Gemini CLI | `gemini mcp add amom uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp --root "$PWD"` |
| OpenCode | `opencode mcp add amom -- uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp --root "$PWD"` |

For Cursor and other MCP-compatible agents, use the configuration examples in [the full setup guide](docs/AGENT_SETUP_PROMPT.md). These commands require `uvx`; if it is not installed, use the setup guide's fallback instructions.

No manual memory commands are part of the daily workflow. Some agents require a one-time restart/reload after their MCP configuration changes.

## Why memories stay attached to the right project

A project-scoped `--root "$PWD"` configuration is the simplest setup: that server always serves one checkout. A single shared server installed globally cannot use a fixed root, because the agent may work in any repository. In that case Amom asks the MCP client for its workspace roots (`roots/list`). If the client does not implement roots, it checks whether the server was launched inside a recognizable project, then falls back to the shared workspace with a warning.

If a response says `shared_workspace: true`, or `project_root` is not the checkout you are working in, call `memory_use_project` once with the absolute path:

```text
memory_use_project(project_root="/absolute/path/to/checkout")
```

The selection is sticky for that MCP session, and `memory_finish_task` links all saved memories to that project. Use `memory_projects` to inspect the registry and `memory_status` to verify the active project.

## What works today

- One local SQLite database shared across connected projects and agents.
- Incremental indexing using SHA-256 content hashes.
- SQLite FTS5 search across source chunks, symbols, and saved memories.
- Python AST extraction and heuristic extraction for other supported languages.
- Basic local import dependency edges.
- Project-scoped and explicitly global memories.
- Compact context packs with source paths, line ranges, and approximate token budgets.
- MCP tools for task-start retrieval, task-completion memory capture, search, recall, indexing, and status. The first task call incrementally reconciles the project index in a worker thread and starts a background watcher; agents do not need to invoke indexing during normal work.
- Dependency-free polling watcher for independent background index refresh.
- Root and nested `.gitignore` filtering and common secret/generated-file exclusions.
- Automatic project detection from the MCP client's workspace roots, with an explicit project-selection tool for clients that do not report roots.
- Schema versioning and migrations, per-project cross-process index locks, and private database permissions.

## Requirements

- Python 3.11+
- SQLite built with FTS5
- MCP extra for agent integration
- `uvx` (recommended for running directly from GitHub)

## Manual developer installation

For contributors and developers who intentionally prefer a local checkout:

```bash
git clone https://github.com/asimawdah/amom.git
cd amom
python -m pip install ".[mcp]"
```

Normal users should use the [AI-agent setup prompt](docs/AGENT_SETUP_PROMPT.md) instead of manually running commands.

## Python library

Amom can also be installed directly from GitHub and used as a Python library:

```bash
python -m pip install "amom[mcp] @ git+https://github.com/asimawdah/amom.git"
```

```python
from amom import Database, remember

database = Database()
project = database.register_project("/absolute/path/to/project")
memory = remember(database, "Use SQLite WAL mode.", root=project["root"], category="decision")
```

Library calls that use the default database honor `AMOM_DB`; CLI and MCP configuration override it with `--db` when needed.

## Shared database

The database is stored in the operating system's user data directory:

- Linux: `~/.local/share/amom/database/amom.sqlite3`
- macOS: `~/Library/Application Support/amom/database/amom.sqlite3`
- Windows: `%LOCALAPPDATA%/amom/database/amom.sqlite3`

Override with `AMOM_DB` when needed. Data stays on the local machine; Amom does not require a cloud service or hosted database.

## MCP tools

| Tool | Purpose |
|---|---|
| `memory_begin_task` | Start a task: incrementally refresh the index and return relevant context. |
| `memory_finish_task` | End a task: save durable summary, decisions, discoveries, pitfalls, and unresolved work. |
| `memory_get_context` | Retrieve a compact context pack for a focused query. |
| `memory_search_code` | Search indexed code chunks and symbols. |
| `memory_remember` | Save a durable project or global memory. |
| `memory_update` | Correct an existing memory in place. |
| `memory_forget` | Delete a wrong or obsolete memory. |
| `memory_recall` | Search saved memories. |
| `memory_index_project` | Manually request an incremental project index refresh. |
| `memory_use_project` | Pin the session to an explicit checkout when automatic detection is wrong. |
| `memory_projects` | List every project registered in the shared database. |
| `memory_status` | Inspect the active project, index, and memory counts. |

Every project-scoped tool accepts an optional `project_root`. The server resolves the project in this order: an explicit `project_root` or `memory_use_project` selection, the MCP client's workspace roots, a project-scoped `--root`, a detectable process working directory, and finally the shared workspace. When the shared workspace is returned, the response includes a warning and the agent should call `memory_use_project` with the absolute checkout path. All servers share the same local database; project memories stay isolated, and only explicitly global memories are shared.

## Security and privacy

- No cloud service, telemetry, or hosted database is required.
- The indexer skips common environment files, credential-like filenames, private-key extensions, symlinks, binary files, and generated directories.
- Never save credentials, access tokens, private keys, or other secrets as memories.
- The local database can contain source excerpts and project knowledge. Protect it as you would protect your source checkout. The database is plaintext SQLite in a private `0700` directory with `0600` file permissions, but it is not encrypted at rest; use full-disk encryption if that threat matters to you.

## Development

```bash
python -m pip install -e ".[dev,mcp]"
pytest
ruff check src tests
```

## Roadmap

- Tree-sitter parsing and language-aware symbol/import extraction.
- Call/reference graph and change-impact analysis.
- Memory provenance, confidence, freshness, deduplication, and superseding facts.
- Retrieval evaluation and optional local semantic search.
- Native setup/integration helpers for more coding agents.

## License

MIT. See [LICENSE](LICENSE).
