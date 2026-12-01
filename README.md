# Agent Memory

**One local brain. Every AI agent. Every project.**

Agent Memory is a local-first project knowledge engine designed to help AI coding agents understand a codebase without rediscovering it from scratch on every task. It keeps one shared SQLite database on the developer's machine and exposes project indexing, code search, persistent memories, and compact context packs through a CLI and an optional MCP server.

> Early development: this first release establishes the local storage, incremental indexing, retrieval, and MCP foundations. Symbol and import extraction are intentionally lightweight; deeper language-aware analysis is planned.

## What works today

- A shared local SQLite database for multiple project roots and agents.
- Incremental file indexing using SHA-256 content hashes.
- SQLite FTS5 search across source chunks, extracted symbols, and saved memories.
- Python AST extraction plus heuristic symbol/import extraction for other supported file types.
- Basic import dependency edges when local import paths can be resolved.
- Project-scoped and global memories.
- Compact, JSON-serializable context packs with source paths and line ranges.
- CLI commands, an optional MCP server over stdio, and a dependency-free polling watcher.
- Common generated directories, environment files, and credential-like files are excluded from indexing.

## Requirements

- Python 3.11+
- SQLite built with FTS5 (included in most standard Python distributions)

## Install

This repository is currently in active development. Install from a local checkout:

~~~bash
git clone https://github.com/asimawdah/agent-memory.git
cd agent-memory
python -m pip install .
~~~

For MCP integration and local development:

~~~bash
python -m pip install ".[mcp,dev]"
~~~

## Quick start

Run these commands from the project you want to index:

~~~bash
agent-memory init
agent-memory index
agent-memory search "where is authentication handled"
agent-memory context "add Google authentication" --max-tokens 2000
agent-memory remember "AuthRepository owns the authentication persistence boundary" --category decision
agent-memory recall "authentication persistence"
agent-memory status
~~~

The same database is shared across all projects by default. Use the global scope with remember to store a device-wide convention instead of a project-specific fact:

~~~bash
agent-memory remember "Prefer small, focused pull requests" --scope global --category workflow
~~~

### Database location

The database is stored in the operating system's user data directory using platformdirs:

- Linux: ~/.local/share/agent-memory/database/agent-memory.sqlite3
- macOS: ~/Library/Application Support/agent-memory/database/agent-memory.sqlite3
- Windows: %LOCALAPPDATA%/agent-memory/database/agent-memory.sqlite3

Override the location with AGENT_MEMORY_DB or the global --db option. The database is local and is not uploaded by Agent Memory.

## Keep the index updated automatically\n\nRun the watcher from the project directory. It checks file metadata at the selected interval and refreshes the index when files are added, changed, or removed:\n\n~~~bash\nagent-memory watch --interval 1\n~~~\n\nThe watcher uses polling rather than OS-specific file notification APIs, so it works consistently across supported platforms without an extra dependency. The initial check indexes the project; subsequent checks only invoke the incremental indexer after a metadata change is detected. Stop it with Ctrl+C.\n\n## Connect an MCP-compatible agent

Install the MCP extra, then register the server in your agent's MCP configuration. Example configuration for clients that support stdio MCP servers:

~~~json
{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory",
      "args": ["mcp", "--root", "/absolute/path/to/your/project"]
    }
  }
}
~~~

The initial MCP tools are:

| Tool | Purpose |
|---|---|
| memory_get_context | Retrieve relevant code, symbols, dependencies, and memories for a task. |
| memory_search_code | Search indexed chunks and symbols. |
| memory_remember | Store a project or global memory. |
| memory_recall | Search durable memories. |
| memory_index_project | Incrementally refresh the active project's index. |
| memory_status | Inspect index and memory counts. |

Each MCP server is configured with a project root, while all servers use the same local database. On first startup, the server registers and indexes its project automatically. This keeps project-specific context isolated by default and makes explicitly global memories available across projects.

## How indexing works

1. Walk the project while skipping common generated directories and sensitive file names.
2. Respect root and nested .gitignore files.
3. Hash each supported text file. Unchanged files are not reparsed.
4. Split content into overlapping line chunks and index those chunks with FTS5.
5. Extract Python symbols using the standard-library AST; use conservative pattern extraction for other languages.
6. Extract imports and resolve local file relationships where possible.
7. Remove records for deleted files and refresh the project's dependency edges.

The first version supports common Python, JavaScript/TypeScript, Dart, Java/Kotlin, Go, Rust, Swift, C/C++, C#, Ruby, PHP, web, configuration, SQL, shell, and documentation file types. Language-specific parsing and graph coverage will improve incrementally.

## Security and privacy

- No cloud service, telemetry, or hosted database is required.
- The indexer skips .env files (except example/template files), common credential file names, private-key extensions, symlinks, binary files, and generated directories.
- The database may contain source-code excerpts and saved memories. Protect the local data directory as you would protect your source checkout.
- Do not store credentials, access tokens, or other secrets as memories.

## Development

~~~bash
python -m pip install -e ".[dev,mcp]"
pytest
ruff check src tests
~~~

## Roadmap

- Stronger Tree-sitter-based parsing and language-specific import resolution.
- File watching and incremental updates while agents are working.
- Better graph traversal, call relationships, and change-impact analysis.
- Retrieval evaluation (Recall@K, MRR, latency, and token-budget quality).
- Memory lifecycle controls: provenance, freshness, deduplication, review, and superseding facts.
- Agent setup commands for Claude Code, Codex, Cursor, and OpenCode.
- Optional local semantic search using embeddings.

## License

MIT. See LICENSE.
