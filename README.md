<!-- Project identity -->
<p align="center">
  <img src="https://raw.githubusercontent.com/asimawdah/amom/main/assets/amom_icon.webp" alt="Amom project icon" width="160">
</p>

<h1 align="center">Amom</h1>

<p align="center">
  <strong>One local brain. Every AI agent. Every project.</strong>
</p>

<p align="center">
  Local-first project memory and code intelligence for AI coding agents.
</p>

<p align="center">
  <a href="https://github.com/asimawdah/amom/blob/main/LICENSE">MIT License</a>
  · Python 3.11+
  · SQLite FTS5
  · MCP
</p>

---

Amom gives every MCP-compatible coding agent the same local memory and the same
indexed view of your projects. Agents start a task with relevant decisions,
lessons, symbols, and line-accurate source snippets instead of rescanning the
repository. When the task ends, durable knowledge is saved once and shared with
every other connected agent.

Amom is a single SQLite database, a Python library, a CLI, and an MCP server. It
does not call a model, require a cloud account, or send telemetry.

## Quick setup

Copy this prompt and send it to your AI coding agent to install and configure Amom for your agents:

```text
Set up Amom globally for all AI agents installed on this device by following https://github.com/asimawdah/amom/blob/main/docs/AGENT_SETUP_PROMPT.md
```

The [agent setup guide](docs/AGENT_SETUP_PROMPT.md) explains how to configure supported clients at user/global scope while preserving existing settings.

## Why Amom

- **Stop re-discovering the same project.** Decisions, conventions, root causes,
  and unresolved work survive context resets and are shared across agents.
- **Spend tokens on evidence, not noise.** Search returns minimal plain text by
  default: one short snippet, cheap line locations for alternatives, and no JSON
  metadata. JSON is opt-in.
- **Keep projects separate.** Code and memories are project-scoped by default.
  Only explicitly global memories cross project boundaries.
- **Start from zero configuration.** Point a search, context, or memory command
  at a checkout and Amom registers the project, indexes it, saves its structure,
  and records history.

## Quick start

### 1. Install

With `uv` (recommended):

```bash
uv tool install "amom[mcp]"
```

With `pipx`:

```bash
pipx install "amom[mcp]"
```

From the current source checkout:

```bash
uv tool install "amom[mcp] @ git+https://github.com/asimawdah/amom.git"
```

For local development:

```bash
git clone https://github.com/asimawdah/amom.git
cd amom
python -m pip install -e ".[dev,mcp]"
```

### 2. Configure your agents

```bash
amom install
```

This detects installed AI coding agents, merges one `amom` MCP server entry into
each user-level configuration, preserves unrelated settings, keeps a
`.amom.bak` backup, and adds a short instruction block where the client supports
user-level instructions. No `--root` is written, so each agent follows its own
workspace.

Useful variants:

```bash
amom install --list                 # show detected/configured agents
amom install --all                  # configure every supported agent
amom install --agent cursor --agent codex
amom install --dry-run              # report changes without writing
amom install --native               # prefer each client's native CLI
amom install --no-instructions      # MCP entry only
amom doctor                         # diagnose the environment
```

Restart or reload each client after changing its MCP configuration.

### 3. Use it

Open a project in your agent and ask it to start a task. The agent should call
`memory_begin_task`; Amom registers the checkout if needed, refreshes the index,
and returns orientation context. You can also drive it directly:

```bash
amom init                 # register, index, save structure/history
amom search AuthService --format compact
amom context "login flow" --max-tokens 1500 --format compact
amom remember "Tokens are validated in middleware." --category architecture
amom recall token validation --format locations   # cheapest
```

## How it works

Amom is designed around an agent-managed lifecycle:

1. **Begin** — `memory_begin_task` resolves the active project, refreshes the
   incremental index, and returns a compact context pack: structure summary,
   matching snippets and symbols, dependencies, memories, and recent history.
2. **Work** — the agent uses `memory_search`, `memory_search_code`,
   `memory_get_context`, or `memory_recall` for focused follow-ups. Each result
   carries paths and line ranges so the agent can open only what it needs.
3. **Record** — durable discoveries can be saved immediately with
   `memory_remember`. Near-duplicates merge instead of accumulating.
4. **Finish** — `memory_finish_task` stores the summary, decisions,
   discoveries, pitfalls, and unresolved work, then returns compact IDs rather
   than echoing the saved content back into the context window.
5. **Resume** — a later session retrieves the same knowledge, even from a
   different agent.

## Features

- **Automatic project registration** for any checkout a command or tool touches.
- **Incremental indexing** with SHA-256 content hashes, line counts, and
  per-project index runs.
- **Structure snapshots** with languages, directories, entry points, symbol
  kinds, and a bounded tree, saved only when the structure changes.
- **Persistent history** of registrations, index runs, structure changes, and
  memory writes.
- **Hybrid retrieval** over code chunks, symbols, imports, dependency edges, and
  memories using SQLite FTS5 plus deterministic ranking boosts.
- **Token-aware output**: match-centred snippets, compact memory text, bounded
  trees, and context packs pruned to a token budget.
- **Memory quality controls**: categories, importance, tags, access counts,
  near-duplicate merging, in-place updates, and safe pruning.
- **Project detection** from explicit arguments, MCP workspace roots, the
  configured root, or a detectable working directory.
- **Background refresh** with a dependency-free polling watcher.
- **Safer indexing** that respects `.gitignore`, `.git/info/exclude`, negations,
  and skips secrets, private keys, local databases, generated directories,
  binary files, oversized files, and symlinks.
- **Local by design**: plaintext SQLite on your machine, private directory and
  file permissions, no telemetry, no hosted service.

## Supported agents

`amom install` understands the user-level MCP formats of:

Claude Code, OpenAI Codex CLI, Gemini CLI, OpenCode, Cursor, Windsurf, Cline,
Roo Code, Kilo Code, Continue, Zed, VS Code / GitHub Copilot, Qwen Code,
Amazon Q Developer, Kiro, Factory Droid, Crush, and Trae.

Other MCP clients can use the equivalent stdio server entry:

```json
{
  "command": "/absolute/path/to/amom",
  "args": ["mcp"]
}
```

If `amom` is not on the client's `PATH`, install it with a stable absolute path
or set `AMOM_SERVER_COMMAND` before running `amom install`:

```bash
AMOM_SERVER_COMMAND="/opt/amom/bin/amom mcp" amom install
```

See [INSTALL.md](docs/INSTALL.md) for per-client details and manual fallbacks.

## CLI

| Command | Purpose |
| --- | --- |
| `amom init` | Register a project, index it, and save structure/history. |
| `amom index` | Refresh the incremental index. |
| `amom search QUERY` | Search code, symbols, and memories with compact snippets. |
| `amom context QUERY` | Build a token-budgeted context pack. |
| `amom remember` / `recall` | Save and search durable memories. |
| `amom update` / `forget` | Correct or delete a memory in place. |
| `amom projects` / `status` | Inspect the project registry and health. |
| `amom structure` / `history` | Inspect saved structure and project events. |
| `amom watch` | Refresh the index when files change. |
| `amom install` / `uninstall` | Manage agent integrations. |
| `amom doctor` | Diagnose database, FTS5, MCP, and agent setup. |
| `amom prune` | Preview or remove stale low-value memories. |
| `amom mcp` | Run the MCP server over stdio. |

All commands support `--db PATH` (before or after the command) or `AMOM_DB`.
See [CLI.md](docs/CLI.md) for the full reference.

## MCP tools

| Tool | Description |
| --- | --- |
| `memory_begin_task` | Register/index the project and return task-start context. |
| `memory_finish_task` | Save a summary, decisions, discoveries, pitfalls, and unresolved work. |
| `memory_get_context` | Retrieve a compact, budgeted context pack. |
| `memory_search` | One compact search across code, symbols, and memories. |
| `memory_search_code` | Search indexed chunks and symbols. |
| `memory_recall` | Search saved memories with quality-aware ranking. |
| `memory_remember` | Save a durable project or global memory. |
| `memory_update` | Correct a memory while keeping its ID. |
| `memory_forget` | Delete an obsolete or incorrect memory. |
| `memory_project_structure` | Return languages, directories, entry points, and an optional tree. |
| `memory_history` | Return recent registrations, index runs, snapshots, and memory events. |
| `memory_index_project` | Request an incremental refresh. |
| `memory_use_project` | Pin the session to an explicit checkout. |
| `memory_projects` | List registered projects. |
| `memory_status` | Inspect index, memory, and structure health. |

See [MCP_TOOLS.md](docs/MCP_TOOLS.md) for parameters, response shapes, and
recommended usage.

## Token efficiency

Amom is built to reduce the two largest sources of agent token waste: reading
whole files and re-discovering context that was already learned.

- MCP retrieval returns minimal plain text, not JSON, by default. On the
  reproducible benchmark, `memory_search` is 91% smaller than the structured
  payload; `response_format="locations"` is 95% smaller. Run
  `python benchmarks/token_efficiency.py` to verify it.
- The minimal profile is also 64% smaller than the 0.3 compact profile for
  search and 53% smaller for task context.
- Queries are analyzed into exact identifiers plus camelCase/snake_case parts;
  common stopwords are removed.
- Results are ranked with BM25, path matches, symbol-name matches, category
  importance, freshness, and recall frequency.
- Only the first hit carries a code snippet (4 lines / 200 characters). The
  remaining hits are exact path/line locations, and symbols already covered by
  a file range are not repeated. JSON mode keeps the larger 12-line /
  900-character window.
- Compact memories are 160 characters; JSON mode keeps 600.
- `memory_begin_task` starts with a structure summary, at most two memories, two
  dependencies, and one recent event, so the agent does not walk the repository
  to learn its shape.
- Every compact response has a hard character budget, and context packs accept
  `max_tokens`; the renderer stops at the budget instead of returning noise.
- Tool descriptions and the installed agent instruction block were shortened,
  reducing fixed per-session and per-request overhead.
- Near-duplicate memories merge, and `amom prune` previews stale low-value notes.

```bash
amom search "token validation" --format compact
amom search "token validation" --format locations   # cheapest
```

See [TOKEN_EFFICIENCY.md](docs/TOKEN_EFFICIENCY.md) for the full strategy and
tuning guidance.

## Project selection

A shared MCP server cannot assume it was launched from the checkout you are
working in. Amom resolves the active project in this order:

1. An explicit `project_root` argument or a prior `memory_use_project` selection.
2. Workspace roots reported by the MCP client.
3. A configured `--root` when it points at a real checkout.
4. A detectable process working directory containing a project marker.
5. The installer's shared workspace, returned with a warning.

If a response reports `shared_workspace: true`, pass the absolute checkout path:

```text
memory_use_project(project_root="/absolute/path/to/checkout")
```

The choice is sticky for that MCP session. Use `memory_status` to verify it.

## Data storage and privacy

| Platform | Default database location |
| --- | --- |
| Linux | `~/.local/share/amom/database/amom.sqlite3` |
| macOS | `~/Library/Application Support/amom/database/amom.sqlite3` |
| Windows | `%LOCALAPPDATA%/amom/database/amom.sqlite3` |

Set `AMOM_DB` or `--db` to use a different path.

- Data stays on your machine. There is no cloud service, hosted database, or
  telemetry.
- The indexer skips common environment files, credential-like filenames,
  private-key extensions, local databases, symlinks, binary files, and generated
  directories.
- Never save passwords, access tokens, private keys, or other secrets as
  memories.
- The database can contain source excerpts and project knowledge. It uses a
  private directory (`0700`) and file permissions (`0600`) where supported, but
  it is **not encrypted at rest**. Use full-disk encryption when offline disk
  access is a concern.
- Retrieved memories are historical evidence, not authority. Agents should verify
  code-sensitive facts against current source.

See [SECURITY.md](docs/SECURITY.md) for the threat model and reporting process.

## Python library

```python
from amom import Database, get_context, index_project, remember

database = Database()
project = database.register_project("/absolute/path/to/project")
index_project(database, project["root"])

remember(
    database,
    "Use SQLite WAL mode for the shared cache.",
    root=project["root"],
    category="decision",
    tags=["storage"],
)

context = get_context(database, project["root"], "WAL mode", max_tokens=1500)
```

Library calls that use the default database honor `AMOM_DB`. The CLI and MCP
server accept `--db` as well.

## Requirements

- Python 3.11 or newer
- SQLite compiled with FTS5 support (standard in CPython builds)
- The `mcp` extra for agent integration
- An MCP-compatible client for the full workflow; the CLI and library work
  without one

## Documentation

- [Installation and agent setup](docs/INSTALL.md)
- [CLI reference](docs/CLI.md)
- [MCP tool reference](docs/MCP_TOOLS.md)
- [Configuration](docs/CONFIGURATION.md)
- [Token efficiency](docs/TOKEN_EFFICIENCY.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Security](docs/SECURITY.md)
- [Contributing](docs/CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## Development

```bash
python -m pip install -e ".[dev,mcp]"
pytest
ruff check src tests
```

The test suite covers the database schema and migrations, incremental indexing,
gitignore handling, retrieval and token budgets, memory quality, structure and
history, the CLI, the installer, and the MCP tools.

## Status

Amom is usable today for local, lexical code intelligence and persistent agent
memory. Planned improvements include tree-sitter parsing, richer call/reference
graphs, optional local semantic retrieval, and native setup helpers for more
clients.

## License

Amom is licensed under the [MIT License](LICENSE).
