# Architecture

## Design goals

1. **One local knowledge store.** Multiple projects and MCP server processes
   share a single SQLite database on the device.
2. **Project isolation by default.** Code, symbols, structure, and memories are
   scoped to a registered project. Only explicitly global memories cross project
   boundaries.
3. **Zero-configuration start.** Point a retrieval or memory command or tool at a
   checkout and the project is registered, indexed, and given a saved structure
   and history.
4. **Incremental work.** Metadata is a cheap change trigger; SHA-256 is the
   source of truth for reparsing.
5. **Evidence before inference.** Results include relative paths and exact line
   ranges. Retrieved memories retain category, scope, and timestamps.
6. **Small agent responses.** Snippets and context packs are bounded by explicit
   character and token budgets.
7. **No required model runtime.** Indexing and lexical retrieval work offline,
   without an LLM or network call.

## Modules

| Module | Responsibility |
| --- | --- |
| `config.py` | Paths, environment overrides, size limits, ignored paths, unsafe-root policy. |
| `database.py` | Schema and migrations; project, memory, run, snapshot, and event persistence. |
| `indexer.py` | Filesystem walk, ignore rules, chunks, symbols, imports, relations, index runs. |
| `search.py` | Query analysis, FTS query building, snippets, category normalization, similarity. |
| `retrieval.py` | Code and memory search, context packs, deduplication, updates, deletion, pruning. |
| `render.py` | Compact text rendering with hard character budgets; `locations` and `json` fallbacks. |
| `structure.py` | Structure snapshots and compact summaries. |
| `projects.py` | MCP project resolution, workspace roots, process-directory fallback. |
| `watcher.py` | Dependency-free polling refresh loop. |
| `locks.py` | Cross-process per-project index locks. |
| `cli.py` | Commands, JSON output, automatic project creation. |
| `installer.py` | Agent matrix, JSON/JSONC/TOML merging, instructions, uninstall, doctor. |
| `mcp_server.py` | FastMCP tools, index coordinator, per-project watcher threads. |

## Runtime flow

```text
AI agent
   │ MCP over stdio, or CLI
   ▼
Amom API
   ├── Project resolver ──────► projects table
   ├── Incremental indexer
   │     ├── filesystem + .gitignore + .git/info/exclude
   │     ├── metadata fast path
   │     ├── SHA-256 content check
   │     ├── 80-line chunks with 12-line overlap
   │     ├── Python AST / regex symbol extraction
   │     └── import parsing + local relation edges
   ├── Retrieval
   │     ├── query analysis and FTS5 BM25
   │     ├── match-centred snippets
   │     ├── memory ranking and deduplication
   │     └── token-budgeted context packs
   └── Structure and history
         ├── project_snapshots
         ├── project_runs
         └── project_events
   ▼
SQLite database (WAL, FTS5, private permissions)
```

## Project resolution

A server launched with an explicit `--root` serves that checkout. A shared
server cannot infer a project from its own launch directory, so every tool call
resolves a project in this order:

1. an explicit `project_root` argument;
2. a prior `memory_use_project` or environment selection (sticky for the
   session);
3. the MCP client's `roots/list` workspace roots;
4. the configured `--root` when it is a real checkout;
5. the nearest process working directory containing a project marker;
6. the installer's shared workspace, returned with a warning.

Successful roots responses are cached briefly to avoid a protocol round-trip on
every call. An unsupported-roots failure is cached so clients without the
capability do not pay for a request that cannot succeed.

A home directory or filesystem root is rejected unless
`AMOM_ALLOW_UNSAFE_ROOT=1` is set. The shared installer workspace is registered
as an identity but is never indexed automatically.

## Storage model

Schema version 3. Migrations run when the database is opened.

| Table | Contents |
| --- | --- |
| `metadata` | Schema version and applied migration markers. |
| `projects` | Canonical root, name, timestamps, last use, last index time. |
| `files` | Path, language, SHA-256, size, mtime, line count, index time. |
| `chunks` | Overlapping source excerpts with start/end lines. |
| `chunk_fts` | FTS5 index over chunk path and content. |
| `symbols` | Extracted definitions, qualified names, kinds, line ranges, signatures. |
| `symbol_fts` | FTS5 index over qualified names and signatures. |
| `imports` | Extracted import statements with source lines. |
| `relations` | Resolved local file-to-file import edges with confidence. |
| `memories` | Project-scoped or global knowledge, category, importance, tags, access metadata. |
| `memory_fts` | FTS5 index over memory content and category. |
| `project_runs` | One row per index run with counts, duration, trigger, truncation; the latest 200 per project are retained. |
| `project_snapshots` | Structure snapshots; the latest 20 are retained. |
| `project_events` | Registration, index, structure, and memory events; the latest 500 per project are retained. |

All write operations use SQLite transactions. WAL mode allows concurrent readers
while writes are serialized. Indexing also takes a per-project lock file next to
the database (`database/locks/<hash>.lock`) using `flock` on POSIX and
`msvcrt.locking` on Windows. This serializes refreshes across threads and
independently launched MCP processes. The busy timeout is 30 seconds.

The database and its directory use private permissions (`0600`/`0700`) where
supported. The database is plaintext SQLite, not encrypted.

## Indexing pipeline

1. **Resolve and register** the project. Unsafe roots are rejected.
2. **Walk** without following symlinks. Directory entries are pruned early when
   ignored.
3. **Apply ignore rules** from the root and nested `.gitignore` files plus
   `.git/info/exclude`. Rules are applied in order so `!` negations can
   re-include a path.
4. **Filter files** by language mapping, size, binary/NUL content, UTF-8
   decoding, and credential/local-database patterns.
5. **Fast path:** if size and mtime are unchanged, skip content reads.
6. **Hash:** if content changed, parse; if only metadata changed, refresh
   metadata without reparsing.
7. **Chunk** changed files into 80-line windows with 12-line overlap.
8. **Extract symbols.** Python uses the standard-library AST (classes and
   functions, including class methods). Other languages use deterministic regex
   patterns for common class/function forms.
9. **Extract imports** and resolve local targets to file IDs. Unresolvable
   imports are retained as import rows but produce no relation edge.
10. **Reconcile deletions** unless the file limit truncated the scan. Unseen
    files are not proven deleted in a truncated scan.
11. **Record the run** and an index event, then **save a structure snapshot**
    only when the structure hash changed.

The file metadata path is intentionally cheap so a task-start refresh on a large
repository does not re-read unchanged files. SHA-256 remains the authority for
content changes.

## Retrieval

### Code and symbols

`query_terms` extracts up to 16 ordered, de-duplicated terms. It keeps original
tokens, splits camelCase/snake_case/path identifiers, and removes common English
stopwords. Terms are quoted and combined with `OR`, so user input cannot inject
FTS5 syntax.

Chunk ranking starts from BM25 and adds a path-match boost. Symbol ranking uses
BM25 plus exact-name, prefix, and class boosts. Results are diversified to at
most two chunks and three symbols per path.

Each code hit is a match-centred window with the exact snippet line range. JSON
and library responses use up to 12 lines and 900 characters; MCP compact
responses use up to 4 lines and 200 characters, and only the first file hit
carries a snippet. `include_content` returns the full chunk and its chunk range
when explicitly requested, and forces JSON so the compact renderer cannot
silently truncate it.

MCP retrieval tools pass their payload through `render.py`, which emits
line-oriented text (`F` file, `S` symbol, `M` memory, `D` dependency, `E` event)
under a hard character budget. `response_format="locations"` skips snippets and
signatures; `response_format="json"` returns the structured payload for clients
that need every field.

### Memories

Memory ranking combines BM25, freshness over a 30-day decay, importance, category
boost, and capped access count. Project searches include global memories; a
search for an unregistered project returns only global memories. Recalled
memories increment an access counter.

Saving uses exact and near-duplicate detection over normalized token sets. A
merge updates the existing row and FTS entry instead of inserting a duplicate.
Updates keep the memory ID and replace the FTS row.

### Context packs

`get_context` combines the structure summary, code snippets, symbols, memories,
dependency edges touching retrieved files, and the latest four events. The pack
is serialized and compared with `max_tokens × 4` characters. Pruning removes
disconnected dependencies, then the largest remaining item one at a time, and
reports `estimated_chars`, `estimated_tokens`, and `truncated` in JSON mode.

Compact mode then renders the pack through `render.py` under the same
`max_tokens × 4` budget (floor 600 characters). Only the first file hit carries
a snippet (200 characters, 4 lines); later hits are path/line locations. Compact
output caps files, symbols, memories, dependencies, and events, and omits symbols
already covered by a rendered file range. Sections are appended in priority order
and the response ends with `…` if the budget is exhausted.

The budget is a guardrail, not a tokenizer. Four characters per token is a
conservative estimate for English and source code.

## Structure and history

A structure snapshot contains file, symbol, byte, and line totals; language and
directory summaries; entry points and manifests; symbol kinds; and a bounded
tree. The structure hash covers paths, languages, sizes, line counts, and symbol
counts. A snapshot is written only when that hash changes, and old snapshots are
pruned to 20.

Every index run is recorded with its trigger (`cli`, `task`, `watcher`, `mcp`,
`manual`), duration, counts, and truncation flag. Registration, structure saves,
and memory writes also emit events. This history lets a later session see what
changed without reading the repository. Runs and events are trimmed to the latest
200 and 500 rows per project so the shared database stays bounded.

## MCP server

`build_server` constructs a `FastMCP` server separately from its transport so
tests can use the SDK's in-memory client/server session. The server holds a
`ProjectResolver` and an `IndexCoordinator`.

- The first task tool call registers the resolved project, performs an
  incremental refresh in a worker thread, and starts a per-project polling
  watcher.
- The watcher is a daemon thread with a stop event. Transient errors are logged
  and retried instead of killing the thread.
- Index refreshes are serialized per project by a process-local lock and by the
  cross-process lock file inside the indexer.
- Project-scoped tools return a common envelope with `project`, `project_id`,
  `project_root`, `project_source`, and `shared_workspace`.

See [MCP_TOOLS.md](MCP_TOOLS.md) for the tool contracts.

## Installer

The installer defines 18 agent profiles. Each profile records its user-level
configuration path(s), format, detection binary, optional instruction file,
optional native command, and documentation URL.

Installation:

1. Detect via binary on `PATH` or an existing config path.
2. Resolve one server command: explicit override, `AMOM_SERVER_COMMAND`, `amom`
   on `PATH`, or the current interpreter with `-m amom`.
3. Merge one `amom` entry into the client's format.
4. Write a one-time `.amom.bak` backup and replace the file atomically.
5. Add or replace a marked instruction block where the client supports one.

User-level entries never include `--root`; the MCP resolver follows the client
workspace. Native CLI setup is optional and falls back to deterministic file
merging. Uninstall removes only the named entry and the marked instruction
block. JSONC files are parsed and rewritten as normalized JSON, so comments are
not preserved.

## Failure handling

- CLI errors are caught and printed as `error: ...`, with exit code `1`.
- MCP tool errors propagate to the client; the server process stays alive.
- Indexing errors during a watcher refresh are reported and retried.
- A truncated index run does not delete unseen files.
- A corrupt or unparseable agent config is refused rather than overwritten.
- A missing MCP dependency produces an actionable message and exit code `2`.
- Unsafe roots are rejected before registration or indexing.

## Tradeoffs

- **Lexical retrieval** is fast, local, and deterministic, but it misses pure
  paraphrase matches that an embedding model could find. No model runtime or
  network dependency is a deliberate trade.
- **Regex symbol extraction** for non-Python languages is cheap but incomplete.
  Tree-sitter is a possible future replacement.
- **Polling** avoids platform-specific watcher dependencies and missed-event
  complexity, at the cost of detection latency and periodic traversal.
- **Plaintext SQLite** keeps the system inspectable and dependency-free, at the
  cost of relying on filesystem permissions and disk encryption.
- **One shared database** makes cross-agent knowledge possible, but any process
  running as the same user can read every project. It is not a multi-tenant
  security boundary.

## Current limitations

- Python symbols and imports use the standard-library AST. Other languages use
  regex extraction and lack scope and type information.
- Import resolution is heuristic and only records local edges when a target
  resolves unambiguously.
- Retrieval is lexical; there is no semantic or vector search.
- The watcher polls; native filesystem events are not implemented.
- The token estimate is approximate and can undercount non-English text.
- The installer supports JSON, JSONC, and TOML client formats. YAML-based
  client configuration requires manual setup.
- The database is not encrypted at rest.
