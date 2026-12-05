# Configuration

Amom is configured through environment variables, command-line flags, and the
per-client MCP entry. There is no project-local configuration file and no
required configuration to start: point a command or an agent at a checkout and
the project is registered and indexed automatically.

## Database location

| Platform | Default path |
| --- | --- |
| Linux | `~/.local/share/amom/database/amom.sqlite3` |
| macOS | `~/Library/Application Support/amom/database/amom.sqlite3` |
| Windows | `%LOCALAPPDATA%/amom/database/amom.sqlite3` |

The exact path is printed by `amom doctor` and `amom status`. All CLI commands
and MCP server processes on the machine share this database unless overridden.

### Override the database

Use `--db` before or after a command:

```bash
amom --db /tmp/amom.sqlite3 projects
amom projects --db /tmp/amom.sqlite3
```

Or set `AMOM_DB`:

```bash
export AMOM_DB=/tmp/amom.sqlite3
```

Precedence: `--db` > `AMOM_DB` > legacy `AGENT_MEMORY_DB` > platform default.

When using an MCP server, pass `--db` in the server arguments, or set `AMOM_DB`
in the environment the client launches. A user-level server should normally use
the default so all agents share one knowledge store.

The directory is created with `0700` and the database with `0600` where POSIX
permissions are supported. Filesystem permissions are best effort; encryption at
rest is not provided.

## Environment variables

| Variable | Purpose |
| --- | --- |
| `AMOM_DB` | Shared database path. |
| `AMOM_PROJECT_ROOT` | Pin the project root for a process. Useful for an MCP server that cannot receive workspace roots. |
| `AMOM_ALLOW_UNSAFE_ROOT` | Set to `1`, `true`, `yes`, or `on` to allow indexing a home directory or filesystem root. |
| `AMOM_SERVER_COMMAND` | Command that `amom install` writes into agent configurations. Parsed like a shell command. |
| `AMOM_HOME` | Redirects installer-detected user-level paths. Intended for tests and unusual sandboxes. |
| `AGENT_MEMORY_DB` | Legacy alias for `AMOM_DB`. |
| `AGENT_MEMORY_PROJECT_ROOT` | Legacy alias for `AMOM_PROJECT_ROOT`. |
| `AGENT_MEMORY_ALLOW_UNSAFE_ROOT` | Legacy alias for `AMOM_ALLOW_UNSAFE_ROOT`. |

`AMOM_HOME` affects where the installer looks for and writes agent
configuration. It does not move the database; use `AMOM_DB` for that.

### Pinning a project

A global MCP server follows its client's workspace roots. If a client cannot
report roots, pin the checkout for that server process:

```bash
AMOM_PROJECT_ROOT=/absolute/path/to/checkout amom mcp
```

This is a fallback, not the default. Pinning one checkout in a user-level
configuration defeats the purpose of a shared server.

### Allowing an unsafe root

Amom rejects a home directory or filesystem root because indexing either would
crawl unrelated private files. Only relax this deliberately:

```bash
AMOM_ALLOW_UNSAFE_ROOT=1 amom init --root "$HOME"
```

Prefer pointing at a real checkout.

## Indexing defaults

| Setting | Default | Where it applies |
| --- | --- | --- |
| Maximum file size | `1,000,000` bytes | `init`, `index`, `watch`, automatic indexing |
| Maximum indexable files | `50,000` | `init`, `index`, automatic indexing |
| Chunk size | `80` lines | Indexing |
| Chunk overlap | `12` lines | Indexing |
| Maximum structure tree entries | `200` | Structure snapshots; hard cap `2,000` |
| Saved snapshots per project | `20` | Structure history |
| Watch interval | `1.0` second | `amom watch`; MCP watcher uses `2.0` seconds |
| Watch minimum interval | `0.2` seconds | `amom watch` |

Override the file limits per index run:

```bash
amom index --max-file-bytes 2000000 --max-files 100000
```

A run that reaches `--max-files` returns `truncated: true` and does not delete
unseen files.

### What is indexed

Amom indexes files with a recognized language or special name. The mapping
covers Python, JavaScript, TypeScript, Dart, Java, Kotlin, Go, Rust, Ruby, PHP,
Swift, C/C++, C#, Markdown/MDX, reStructuredText, text, TOML, YAML, JSON, XML,
SQL, shell, HTML, CSS/SCSS, Vue, Svelte, Gradle, properties, Dockerfiles,
Makefiles, Justfiles, Procfiles, Gemfiles, Rakefiles, `.gitignore`, and
`.dockerignore`.

Files without a recognized extension or name are ignored.

### What is skipped

The indexer skips:

- symlinks, including symlinked directories;
- files larger than the size limit;
- binary files containing NUL bytes;
- files that are not valid UTF-8;
- `.gitignore` matches and `.git/info/exclude` matches, including `!` negations;
- generated, dependency, cache, and build directories such as `.git`,
  `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`, `target`,
  `.next`, `.dart_tool`, `coverage`, `Pods`, `DerivedData`, `.terraform`, and
  similar;
- local tool state and credential directories such as `.ssh`, `.gnupg`,
  `.aws`, `.azure`, `.kube`, `.docker`, `.npm`, `.cargo`, `.config`, `.local`;
- environment files except `.env.example`, `.env.sample`, and
  `.env.template`;
- credential-like names such as `.git-credentials`, `.netrc`, `.pgpass`,
  `id_rsa`, `id_ed25519`, `credentials.json`, `secrets.json`,
  `service-account.json`, `auth.json`, and `token.json`;
- private-key and local-database extensions such as `.pem`, `.key`, `.p12`,
  `.pfx`, `.keystore`, `.jks`, `.sqlite`, `.sqlite3`, `.db`, and `.db3`.

These filters reduce accidental ingestion. They are not a complete secret
scanner; see [SECURITY.md](SECURITY.md).

## Retrieval defaults

| Setting | Default | Notes |
| --- | --- | --- |
| Search results per category | `8` | CLI `search`, `context`. MCP uses `2` (`memory_search`, `memory_search_code`) or `3` (`memory_begin_task`, `memory_get_context`, `memory_recall`). |
| Compact file hits | `3` files, `1` snippet | Later file hits are exact path/line locations only. |
| Compact symbols and memories | `2` each | `memory_recall` returns up to `3` memories. |
| Compact snippet lines | up to `4` | Match-centred window in compact text. |
| JSON snippet lines | up to `12` | Match-centred window in JSON and library responses. |
| Compact snippet characters | `200` | Further trimmed to the response budget. |
| JSON snippet characters | `900` | CLI `--max-chars` and library default. |
| Compact memory characters | `160` | `memory_recall`, `memory_search`, and task context. |
| JSON memory characters | `600` | `memory_recall --format json` and library default. |
| Context token budget | `600` | MCP task tools; CLI default is `2000`. Approximate, four characters per token. |
| Compact search budget | `900` characters | Hard cap for `memory_search` and `memory_search_code`. |
| Compact context budget | `max_tokens × 4`, floor `600` | Hard cap for `memory_begin_task`, `memory_get_context`, and CLI `--format compact`. |
| Compact recall budget | `700` characters | Hard cap for `memory_recall`. |
| Locations response budget | `600` | Hard cap when only paths and line numbers are returned. |
| Result limit clamp | `1..50` | Library search and recall clamp the requested limit. |
| Memory content limit | `20,000` characters | Hard storage limit. |
| Tags per memory | `12` | Each tag truncated to 40 characters. |

The MCP retrieval tools accept `response_format="compact"` (default),
`"locations"`, or `"json"`. Compact text omits scores, timestamps, repeated
project metadata, and JSON punctuation; `locations` also omits snippets. Use
JSON when a client needs the full envelope or an exact machine-readable shape.

The `max_tokens` budget is an estimate, not a tokenizer. It is deliberately
conservative. When a pack is truncated, narrow the query instead of raising the
budget and reading noise. The defaults are intentionally small: ask a focused
follow-up rather than pre-emptively increasing `limit` or `max_tokens`.

## Memory categories

Categories are normalized and ranked. See the
[category table](MCP_TOOLS.md#categories) for defaults. Custom categories are
accepted and stored (up to 64 characters), but they do not receive a
category-specific boost.

Near-duplicate detection compares normalized token sets for memories in the same
scope. A sufficiently similar memory is updated in place, merging tags and
keeping the higher importance. This keeps recall results small and prevents the
same fact from being retrieved repeatedly under different wording.

## History and retention

Amom records:

- project registration;
- every index run with counts, trigger, duration, and truncation status;
- structure snapshots when the structure hash changes, keeping the latest 20;
- memory saves, updates, and deletions.

To keep a long-lived shared database bounded, each project keeps its latest 200
index runs and 500 events; older rows are trimmed automatically as new ones are
written. `amom prune` targets low-value memories only; it does not delete project
rows, files, runs, or events. To reset a project completely, delete its row from
the database (cascade removes files, chunks, symbols, imports, relations, runs,
snapshots, and project memories) or delete the database and reindex.

## Concurrency

- SQLite runs in WAL mode with a 30-second busy timeout.
- Writers are serialized by SQLite.
- Index refreshes also take a per-project lock file next to the database
  (`database/locks/<hash>.lock`), so independently launched MCP processes do not
  interleave writes for the same checkout.
- Structure snapshots, runs, and events are written in the same transaction as
  the index update where applicable.

Running many agents against one machine is supported. Running them against one
network filesystem is not a tested configuration; use a local disk.

## Timestamps

SQLite `CURRENT_TIMESTAMP` is UTC. `age_days` and freshness calculations use the
database clock. The CLI does not convert timestamps to local time.

## Integration configuration

The exact per-client MCP entry, instruction file, and manual fallback are
documented in [INSTALL.md](INSTALL.md#supported-agents). The installer resolves
the server command from `--server-command`, `AMOM_SERVER_COMMAND`, `amom` on
`PATH`, or the current Python interpreter. It never writes a `--root` for a
user-level entry.

## Examples

Isolate a test database and project:

```bash
export AMOM_DB=/tmp/amom-test/amom.sqlite3
amom init --root /tmp/example-project
amom status --root /tmp/example-project
```

Use a larger index budget for a monorepo:

```bash
amom index --max-file-bytes 2000000 --max-files 150000
```

Run a global server pinned to one checkout for a client without roots support:

```json
{
  "command": "/absolute/path/to/amom",
  "args": ["mcp", "--root", "/absolute/path/to/checkout"]
}
```

Use a different database for an experimental agent session:

```bash
AMOM_DB=/tmp/amom-experiment.sqlite3 amom context "retry logic"
```
