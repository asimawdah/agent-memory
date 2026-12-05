# CLI reference

```
amom [--db PATH] COMMAND [OPTIONS]
```

The CLI prints JSON to standard output. Progress, warnings, and the `watch`
banner go to standard error, so `amom ... | jq` is safe.

## Global options

| Option | Description |
| --- | --- |
| `--version` | Print the Amom version and exit. |
| `--db PATH` | Use a specific SQLite database. Accepted before or after the command. |
| `-h`, `--help` | Show help for the program or a command. |

The database path is resolved from `--db`, then `AMOM_DB`, then the platform
default described in [Configuration](CONFIGURATION.md#database-location).

## Project options

Commands that operate on a project accept:

| Option | Default | Description |
| --- | --- | --- |
| `--root PATH` | current directory | Project checkout. |
| `--name NAME` | directory name | Display name used by list and status output. |

The root is resolved to an absolute path. A home directory or filesystem root is
rejected unless `AMOM_ALLOW_UNSAFE_ROOT=1` is set.

Most commands auto-register a checkout that has never been seen and run the
first index automatically. There is no required separate `init` step.

## Commands

### `amom init`

Register a project, index it, and save its structure and first history entries.

```bash
amom init
amom init --root /path/to/checkout --name "My Project"
amom init --no-index
```

| Option | Default | Description |
| --- | --- | --- |
| `--no-index` | off | Register only. |
| `--max-file-bytes N` | `1000000` | Skip larger files. |
| `--max-files N` | `50000` | Stop after this many indexable files. |

Output:

```json
{
  "registered": true,
  "project": {
    "id": 1,
    "root": "/path/to/checkout",
    "name": "checkout",
    "indexed_at": "2026-01-01 12:00:00"
  },
  "index": {
    "scanned": 42,
    "indexed": 42,
    "added": 42,
    "symbols": 118,
    "duration_seconds": 0.03
  },
  "structure": {
    "file_count": 42,
    "symbol_count": 118,
    "languages": {"python": {"files": 30, "lines": 4200}}
  },
  "next": "amom status"
}
```

### `amom index`

Refresh the incremental index. Only files whose metadata changed are re-read,
and a SHA-256 check decides whether the content really changed.

```bash
amom index
amom index --root /path/to/checkout
```

Accepts `--max-file-bytes` and `--max-files`. The output is the index result:

```json
{
  "project": "checkout",
  "project_root": "/path/to/checkout",
  "scanned": 42,
  "indexed": 2,
  "added": 0,
  "updated": 2,
  "unchanged": 40,
  "deleted": 0,
  "skipped": 0,
  "symbols": 5,
  "truncated": false,
  "duration_seconds": 0.01
}
```

A `truncated: true` result means the file limit stopped the scan. Deletions are
not applied in that case because unseen files are not proven deleted.

### `amom search QUERY`

Search indexed code, symbols, and memories in one call.

```bash
amom search AuthService
amom search "token validation" --limit 5
amom search "login flow" --include-content
```

| Option | Default | Description |
| --- | --- | --- |
| `--limit N` | `8` | Maximum results per category. |
| `--max-chars N` | `900` | Snippet or memory character limit. |
| `--include-content` | off | Return the full indexed chunk instead of a snippet. Forces JSON output. |
| `--format` | `json` | `json`, `compact` text, or `locations` (paths and lines only). |

JSON mode returns each file hit with `path`, `language`, `start_line`,
`end_line`, `snippet`, and `score`, each symbol with `name`, `qualified_name`,
`kind`, `path`, line range, and `signature`, and `memories` with compact memory
records.

`--format compact` returns the same evidence as short text lines and is usually
60–70% smaller. Only the first file hit carries a snippet; later hits are exact
path/line locations. Compact output uses fixed minimal snippets (200 characters,
4 lines) and ignores `--max-chars`. `--format locations` drops snippets and
returns only paths, ranges, symbol locations, and memory identifiers; it is the
cheapest option.

```bash
amom search "token validation" --format compact
amom search "token validation" --format locations
```

Prefer this command when you want a quick answer. Use `context` when you want a
single token-budgeted pack.

### `amom context QUERY`

Build a context pack: project structure, matching code, symbols, memories,
dependency edges, recent history, and budget metadata.

```bash
amom context "login flow"
amom context "database migration" --max-tokens 1200 --limit 5
```

| Option | Default | Description |
| --- | --- | --- |
| `--max-tokens N` | `2000` | Approximate output budget (4 characters per token). |
| `--limit N` | `8` | Maximum code, symbol, and memory results. |
| `--max-chars N` | `900` | Snippet or memory character limit. |
| `--include-content` | off | Return full chunks instead of snippets. Forces JSON output. |
| `--format` | `json` | `json`, `compact` text, or `locations` (paths and lines only). |

In JSON mode the `limits` object reports `estimated_chars`, `estimated_tokens`,
and `truncated`; sections are removed from the end of the pack until it fits.
`--format compact` renders the same pack as short text with a hard character
budget of `max_tokens × 4` (floor 600), one snippet, and fixed 200-character
snippets. `--format locations` drops snippets entirely.

```bash
amom context "login flow" --format compact --max-tokens 1200
```

### `amom remember CONTENT`

Save a durable memory.

```bash
amom remember "Tokens are validated in middleware." --category architecture
amom remember "Use pnpm, not npm." --category convention --tag tooling
amom remember "Prefer explicit error types." --scope global --category convention
```

| Option | Default | Description |
| --- | --- | --- |
| `--category NAME` | `note` | Category such as `decision`, `architecture`, `convention`, `pitfall`, `discovery`, `progress`, `unresolved`. |
| `--scope project\|global` | `project` | Project memory or globally shared memory. |
| `--tag TAG` | none | Tag to attach. Repeat for several. |
| `--importance 0..1` | category default | Ranking weight. |
| `--root PATH` | current directory | Project for a project-scoped memory. |

Near-duplicate memories are merged. The response includes `id`, `category`,
`content`, `importance`, `tags`, `deduplicated`, and `merged`.

### `amom recall QUERY`

Search saved memories with quality-aware ranking.

```bash
amom recall "token validation"
amom recall "build tool" --limit 5 --max-chars 300
```

| Option | Default | Description |
| --- | --- | --- |
| `--limit N` | `8` | Maximum memories. |
| `--max-chars N` | `600` | Trim each memory body. |
| `--format` | `json` | `json`, `compact` text, or `locations` (identifiers only). |

Ranking combines FTS relevance, freshness, category importance, and recall
frequency. Recalled memories increment an access counter, which is a weak
positive signal and not a popularity contest. Compact output trims each memory to
160 characters; `--max-chars` applies to JSON output.

```bash
amom recall "token validation" --format compact
amom recall "token validation" --format locations
```

### `amom update MEMORY_ID CONTENT`

Correct a memory in place while keeping its ID.

```bash
amom update 12 "Tokens are validated in the auth middleware."
amom update 12 "Prefer explicit error types." --global --category convention
```

| Option | Default | Description |
| --- | --- | --- |
| `--category NAME` | unchanged | New category. |
| `--tag TAG` | unchanged | Replace tags. Repeat for several. |
| `--importance 0..1` | unchanged | New ranking weight. |
| `--global` | off | Update a global memory instead of a project memory. |
| `--root PATH` | current directory | Project that owns the memory. |

The command refuses to update a memory that belongs to a different project or
scope. When `--category` is omitted, the existing category is kept, so a
correction does not silently reclassify a decision as a note.

### `amom forget MEMORY_ID`

Delete a wrong, obsolete, or duplicated memory.

```bash
amom forget 12
amom forget 12 --global
```

| Option | Default | Description |
| --- | --- | --- |
| `--global` | off | Delete a global memory. |
| `--root PATH` | current directory | Project that owns the memory. |

The command refuses cross-project and cross-scope deletion.

### `amom projects`

List every project in the shared database, ordered by last use.

```bash
amom projects
amom projects --db /path/to/amom.sqlite3
```

Each project includes `file_count` and `memory_count`.

### `amom status`

Show the active project's registration, index counts, memory health, structure
summary, and database path.

```bash
amom status
amom status --root /path/to/checkout
```

If the checkout is not registered, the command prints `registered: false` and
exits `1`. It does not register the project as a side effect.

### `amom structure`

Show the latest saved structure snapshot.

```bash
amom structure
amom structure --no-tree
amom structure --limit 10 --max-entries 400
```

| Option | Default | Description |
| --- | --- | --- |
| `--limit N` | `6` | Languages and directories included in the summary. |
| `--max-entries N` | `200` | File entries in the optional tree. |
| `--no-tree` | tree shown | Omit the tree. |

If no snapshot exists yet, one is built and saved.

### `amom history`

Show recent project events and index runs.

```bash
amom history
amom history --kind memory --limit 50
amom history --kind index
```

| Option | Default | Description |
| --- | --- | --- |
| `--limit N` | `20` | Events to return (maximum 200). |
| `--kind PREFIX` | all | Filter by event kind prefix, such as `index`, `memory`, `structure`, or `project`. |

Event kinds include `project.registered`, `index.completed`,
`structure.saved`, `memory.saved`, `memory.updated`, and `memory.deleted`.

### `amom watch`

Poll the project and refresh the index when supported files change.

```bash
amom watch
amom watch --interval 0.5
amom watch --root /path/to/checkout
```

| Option | Default | Description |
| --- | --- | --- |
| `--interval SECONDS` | `1.0` | Poll interval, minimum `0.2`. |
| `--name NAME` | directory name | Display name if the project is new. |

The watcher prints a banner to standard error and one JSON object per successful
refresh to standard output:

```json
{"event": "index_updated", "indexed": 2, "added": 1, "updated": 1, "duration_seconds": 0.01}
```

Indexing errors are reported and retried on the next interval. `Ctrl+C` stops
the watcher cleanly.

### `amom install`

Configure the Amom MCP server for local agents. See
[Installation](INSTALL.md#configure-agents) for the full option matrix and
manual fallbacks.

```bash
amom install
amom install --list
amom install --all
amom install --agent cursor --agent codex
amom install --dry-run
amom install --native
amom install --no-instructions
amom install --server-command "/absolute/path/to/amom mcp"
```

The report lists `configured`, `skipped`, `failed`, and `manual` agents, plus
the resolved `server_command` and whether the run was a dry run. `manual` holds
detected clients that were not configured in this run, so you can see what is
still available to set up.

### `amom uninstall`

Remove the Amom MCP entry and marked instruction block from agent
configurations.

```bash
amom uninstall
amom uninstall --agent cursor --agent codex
amom uninstall --dry-run
```

The report lists `removed` and `unchanged` agents. Other configuration is
preserved.

### `amom doctor`

Diagnose the environment and integration setup.

```bash
amom doctor
amom doctor --strict
```

The report includes:

- Amom and Python versions
- database path, existence, and writability
- SQLite FTS5 availability
- whether the MCP dependency is importable
- the resolved server command and whether it is executable
- per-agent detection and configuration status
- a `warnings` list

`--strict` exits `1` when any warning is present.

### `amom prune`

Preview or delete stale, low-value memories. The default is a dry run.

```bash
amom prune
amom prune --older-than-days 30
amom prune --category progress --category note --apply
amom prune --scope global --older-than-days 180 --apply
```

| Option | Default | Description |
| --- | --- | --- |
| `--scope project\|global` | `project` | Select project or global memories. |
| `--older-than-days N` | `90` | Only memories older than this. |
| `--category NAME` | `progress`, `note` | Category to prune. Repeat for several. |
| `--include-global` | off | Also include global memories when pruning a project. |
| `--apply` | off | Delete matches; without it the command only reports. |

Decisions, architecture notes, conventions, pitfalls, discoveries, and
unresolved work are never selected by default. The response reports `matched`,
`deleted`, `dry_run`, the category list, and up to 50 matching IDs.

### `amom mcp`

Run the MCP server over standard input/output. This is the command agents
launch; you rarely need it directly.

```bash
amom mcp
amom mcp --root /path/to/checkout
amom mcp --db /path/to/amom.sqlite3
```

| Option | Default | Description |
| --- | --- | --- |
| `--root PATH` | auto-detect | Serve one checkout. Omit it for a workspace-following global server. |

If the optional `mcp` dependency is missing, the command explains how to install
it and exits `2`.

## Examples

Search within a specific database and project:

```bash
amom --db /tmp/amom.sqlite3 search "retry policy" --root ~/code/service
amom search "retry policy" --root ~/code/service --db /tmp/amom.sqlite3
```

Save, find, correct, and remove a memory:

```bash
amom remember "The API uses cursor pagination." --category decision
amom recall "pagination"
amom update 7 "The API uses opaque cursor pagination." --category decision
amom forget 7
```

Export compact context for a prompt:

```bash
amom context "serialization format" --max-tokens 800 | jq -r '
  .files[] | "\(.path):\(.start_line)-\(.end_line)\n\(.snippet)\n"
'
```

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success. |
| `1` | Handled error: invalid input, missing project, install failure, or `doctor --strict` with warnings. |
| `2` | Argument parsing failed, `amom install` detected that the MCP extra is missing, or `amom mcp` could not start. |

Errors are printed to standard error as `error: ...`.
