# Agent Memory

**One local brain. Every AI agent. Every project.**

Agent Memory is a local-first persistent memory and code intelligence engine for AI coding agents. It gives connected agents one shared local SQLite knowledge base, so they can retrieve project context at task start and save durable learnings at task completion.

> Early development: the storage, incremental indexing, retrieval, and MCP foundations are available. Language-aware parsing and retrieval quality are still evolving.

## Core idea: the agent owns its memory

The developer should not need to run memory commands during normal work. After one-time setup, the connected agent is responsible for:

- **Before work:** call `memory_begin_task` to retrieve relevant context from the automatically maintained project index.
- **During work:** search existing memories and indexed code instead of repeatedly scanning the repository.
- **After work:** call `memory_finish_task` to preserve durable decisions, discoveries, pitfalls, and unresolved work.
- **When needed:** immediately save important decisions through `memory_remember`.

Agent Memory does not make an agent automatically remember without integration. The agent must be connected through MCP and instructed through its native project rules. The included setup prompt performs this one-time integration.

## Install through your AI agent (recommended)

**Copy this short prompt and send it to your AI agent** while it is open in the project you want to connect:

```text
Set up Agent Memory in this project for automatic use.

Follow the complete installation and integration instructions in:
https://github.com/asimawdah/agent-memory/blob/main/docs/AGENT_SETUP_PROMPT.md

Read that guide first, then configure the MCP server for this AI agent, preserve existing settings, and add the required project instructions. Use your own permitted setup capabilities; do not ask me to run terminal commands. Verify the connection and report any step you could not complete.
```

That short prompt points the agent to the full, maintained setup guide. The guide explains how to detect the current agent, configure its MCP connection, and add automatic task-start retrieval and task-end memory saving instructions.

No manual memory commands are part of the daily workflow. Some agents require a one-time restart/reload after their MCP configuration changes.

For the full setup prompt and supported agent-specific instructions, see [docs/AGENT_SETUP_PROMPT.md](docs/AGENT_SETUP_PROMPT.md).

## What works today

- One local SQLite database shared across connected projects and agents.
- Incremental indexing using SHA-256 content hashes.
- SQLite FTS5 search across source chunks, symbols, and saved memories.
- Python AST extraction and heuristic extraction for other supported languages.
- Basic local import dependency edges.
- Project-scoped and explicitly global memories.
- Compact context packs with source paths, line ranges, and approximate token budgets.
- MCP tools for task-start retrieval, task-completion memory capture, search, recall, indexing, and status. The MCP process performs an initial index reconciliation and keeps it fresh with a background watcher; agents do not need to invoke indexing during normal work.
- Dependency-free polling watcher for independent background index refresh.
- Root and nested `.gitignore` filtering and common secret/generated-file exclusions.

## Requirements

- Python 3.11+
- SQLite built with FTS5
- MCP extra for agent integration

## Manual developer installation

For contributors and developers who intentionally prefer a local checkout:

```bash
git clone https://github.com/asimawdah/agent-memory.git
cd agent-memory
python -m pip install ".[mcp]"
```

Normal users should use the [AI-agent setup prompt](docs/AGENT_SETUP_PROMPT.md) instead of manually running commands.

## Shared database

The database is stored in the operating system's user data directory:

- Linux: `~/.local/share/agent-memory/database/agent-memory.sqlite3`
- macOS: `~/Library/Application Support/agent-memory/database/agent-memory.sqlite3`
- Windows: `%LOCALAPPDATA%/agent-memory/database/agent-memory.sqlite3`

Override with `AGENT_MEMORY_DB` when needed. Data stays on the local machine; Agent Memory does not require a cloud service or hosted database.

## MCP tools

| Tool | Purpose |
|---|---|
| `memory_begin_task` | Start a task: incrementally refresh the index and return relevant context. |
| `memory_finish_task` | End a task: save durable summary, decisions, discoveries, pitfalls, and unresolved work. |
| `memory_get_context` | Retrieve a compact context pack for a focused query. |
| `memory_search_code` | Search indexed code chunks and symbols. |
| `memory_remember` | Save a durable project or global memory. |
| `memory_recall` | Search saved memories. |
| `memory_index_project` | Manually request an incremental project index refresh. |
| `memory_status` | Inspect project index and memory counts. |

Each MCP server is scoped to one project root, while all servers use the same local database. Project memories stay isolated; only explicitly global memories are shared.

## Security and privacy

- No cloud service, telemetry, or hosted database is required.
- The indexer skips common environment files, credential-like filenames, private-key extensions, symlinks, binary files, and generated directories.
- Never save credentials, access tokens, private keys, or other secrets as memories.
- The local database can contain source excerpts and project knowledge. Protect it as you would protect your source checkout.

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
