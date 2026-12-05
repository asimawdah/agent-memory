# MCP tool reference

Amom exposes 15 tools over the Model Context Protocol. The intended lifecycle is:

1. `memory_begin_task` at the start of a task.
2. Focused `memory_search`, `memory_search_code`, `memory_get_context`, or
   `memory_recall` calls while working.
3. `memory_remember` immediately when a durable fact is discovered.
4. `memory_finish_task` at the end of every meaningful task.

The server never indexes during the MCP handshake. The first task tool call
performs an incremental refresh in a worker thread and starts a per-project
watcher.

## Project selection

Every project-scoped tool accepts an optional `project_root`. Resolution order:

1. an explicit `project_root` argument;
2. a prior `memory_use_project` selection (sticky for the session);
3. the MCP client's workspace roots;
4. the configured `--root` when it points at a real checkout;
5. a detectable process working directory containing a project marker;
6. the installer's shared workspace.

In JSON mode, every project-scoped response starts with the same envelope.
Compact responses carry the project name in their first line instead.

| Field | Meaning |
| --- | --- |
| `project` | Display name. |
| `project_id` | Database ID. |
| `project_root` | Absolute checkout path. |
| `project_source` | How the root was selected: `explicit`, `selected`, `client-root`, `configured`, `process-cwd`, or `environment`. |
| `shared_workspace` | `true` when Amom could not resolve a real checkout. |
| `warning` | Present only when `shared_workspace` is `true`; explains how to fix it. |

A shared-workspace response is never indexed automatically. Call
`memory_use_project` with the absolute checkout path once and retry.

## Response formats

The five retrieval tools accept `response_format`:

| Value | Shape | Use for |
| --- | --- | --- |
| `compact` | Plain text, default | Normal agent work. One tiny snippet, then cheap locations. |
| `locations` | Plain text | Cheapest option when the agent only needs paths and line numbers. |
| `json` | Structured object | Programmatic clients that need every field. |

Compact output is line-oriented rather than JSON, so the agent does not pay for
key names, braces, quotes, or repeated project metadata:

```text
# amom:checkout · 2f 2s 1m
F src/auth/service.py:42-45
def validate_token(token):
    claims = decode(token)
    return claims
F src/auth/middleware.py:18-21
S validate_token function src/auth/service.py:42
M #41 decision 2026-12-05: Tokens are validated in middleware.
```

The prefixes are stable: `F` file hit, `S` symbol, `M` memory, `D` dependency,
`E` project event, `!` warning. Only the first file hit carries a snippet; the
rest are exact path/line locations. Symbols already covered by a rendered file
range are omitted. A trailing `…` means the hard character budget trimmed the
response. `locations` drops snippets and symbol signatures entirely.

`include_content=true` forces the JSON payload because a full chunk cannot fit a
compact budget. Pass `response_format="json"` explicitly if a client needs the
old envelope fields (`project_id`, `project_source`, `shared_workspace`, scores,
timestamps, and so on).

## Task lifecycle

### `memory_begin_task`

```
memory_begin_task(
  query: str = "",
  max_tokens: int = 600,
  limit: int = 3,
  include_content: bool = False,
  response_format: str = "compact",
  project_root: str | None = None,
)
```

Registers the project if needed, refreshes the index incrementally, and returns
a compact context pack. Call this before exploring files.

- `query` is a short description of the task. Omit it to receive the
  structure summary and recent events without code or memory hits. A useful
  query names the feature, symbol, error, or subsystem.
- `max_tokens` bounds the estimated response size. The default `600` is a
  minimal task-start pack; sections are pruned until the pack fits.
- `limit` caps each result category. The default `3` is intentionally small;
  ask a narrower follow-up instead of increasing it pre-emptively.
- `include_content` returns full indexed chunks instead of match-centred
  snippets. Use it only when the snippet is insufficient; it forces JSON.
- `response_format` selects `compact`, `locations`, or `json` (see
  [Response formats](#response-formats)).

The following fields apply to `response_format="json"`:

| Field | Meaning |
| --- | --- |
| `query` | The original query. |
| `structure` | File/symbol counts, top languages, top directories, entry points, symbol kinds, snapshot time. |
| `files` | Code hits with `path`, `language`, line range, `snippet`, `score`. |
| `symbols` | Definitions with `name`, `qualified_name`, `kind`, line range, `signature`, `score`. |
| `memories` | Ranked memories with compact content. |
| `dependencies` | Import edges touching a retrieved file. |
| `recent_events` | The latest four project events; compact output shows one. |
| `hint` | A short instruction to open only cited line ranges. |
| `limits` | `max_tokens`, `snippet_chars`, `estimated_chars`, `estimated_tokens`, `truncated`. |

### `memory_finish_task`

```
memory_finish_task(
  summary: str,
  decisions: list[str] | None = None,
  discoveries: list[str] | None = None,
  pitfalls: list[str] | None = None,
  unresolved: list[str] | None = None,
  project_root: str | None = None,
)
```

Saves durable knowledge as project memories. The summary is stored as
`progress`; the other lists use `decision`, `discovery`, `pitfall`, and
`unresolved`. Items that are empty or duplicated within the call are skipped.

The response intentionally does not echo the saved text back:

```json
{
  "project": "checkout",
  "project_id": 1,
  "project_root": "/path/to/checkout",
  "saved": [
    {"id": 41, "category": "decision", "deduplicated": false},
    {"id": 42, "category": "pitfall", "deduplicated": true}
  ],
  "count": 2
}
```

Save only reusable knowledge. Do not save routine narration, temporary state,
secrets, credentials, or guesses.

## Search and context

### `memory_search`

```
memory_search(
  query: str,
  limit: int = 2,
  include_content: bool = False,
  response_format: str = "compact",
  project_root: str | None = None,
)
```

One minimal search across files, symbols, and memories. Prefer it over separate
calls when you need a quick answer. Compact mode shows at most two files (one
snippet), two symbols, and two memories. JSON mode returns `files`, `symbols`,
`memories`, and `returned`.

### `memory_search_code`

```
memory_search_code(
  query: str,
  limit: int = 2,
  include_content: bool = False,
  response_format: str = "compact",
  project_root: str | None = None,
)
```

Searches indexed chunks and extracted symbols. JSON mode returns `files`,
`symbols`, and `returned`. Compact mode gives a snippet to the first file hit
only (up to 4 lines and 200 characters); later hits are exact line locations.
JSON mode uses up to 12 lines and 900 characters. Both report exact line
numbers; symbols already covered by a file range are omitted.

### `memory_get_context`

```
memory_get_context(
  query: str,
  max_tokens: int = 600,
  limit: int = 3,
  include_content: bool = False,
  response_format: str = "compact",
  project_root: str | None = None,
)
```

Same response shape as `memory_begin_task`, but intended for focused follow-up
lookups after the initial orientation. It refreshes the index before
retrieving.

### `memory_recall`

```
memory_recall(
  query: str,
  limit: int = 3,
  max_chars: int = 160,
  response_format: str = "compact",
  project_root: str | None = None,
)
```

Searches saved memories only. Ranking combines FTS relevance, freshness,
category importance, and access count. JSON mode returns `memories` and `count`;
each memory includes `id`, `category`, `content`, `content_truncated`,
`importance`, `tags`, `access_count`, `age_days`, timestamps, and `score`.
Compact mode returns one line per memory with id, category, date, and content.

Use this when the question is about prior decisions or lessons rather than
current code.

## Memory management

### `memory_remember`

```
memory_remember(
  content: str,
  category: str = "note",
  tags: list[str] | None = None,
  importance: float | None = None,
  global_scope: bool = False,
  project_root: str | None = None,
)
```

Saves a durable memory. Near-duplicates merge automatically instead of creating
a second copy. The response contains `memory` (the stored record including
`deduplicated` and `merged`) and `global_scope`.

Use `global_scope: true` only for genuinely reusable developer-wide preferences
or conventions. Amom never infers global scope on its own.

### `memory_update`

```
memory_update(
  memory_id: int,
  content: str,
  category: str | None = None,
  tags: list[str] | None = None,
  importance: float | None = None,
  global_scope: bool = False,
  project_root: str | None = None,
)
```

Corrects a memory in place and keeps its ID. The category is preserved unless a
new one is supplied. Tags are replaced when provided; importance is updated when
provided. Refuses to edit a memory from another project or the wrong scope.

### `memory_forget`

```
memory_forget(
  memory_id: int,
  global_scope: bool = False,
  project_root: str | None = None,
)
```

Deletes a wrong or obsolete memory. Returns `{"id": ..., "deleted": true}`.
Refuses cross-project and cross-scope deletion.

### `memory_use_project`

```
memory_use_project(project_root: str)
```

Pins the MCP session to a checkout and registers/indexes it. Use this once when
another tool reports the shared workspace or the wrong project. Later calls omit
`project_root` and keep using the pinned checkout.

## Project inspection

### `memory_projects`

```
memory_projects()
```

Lists every project in the shared database with `file_count`, `memory_count`,
and timestamps.

### `memory_status`

```
memory_status(project_root: str | None = None)
```

Returns registration state, version, index counts (`files`, `symbols`,
`memories`, `global_memories`, `dependencies`), memory health by category,
stale candidates, and a structure summary.

### `memory_project_structure`

```
memory_project_structure(
  include_tree: bool = False,
  max_entries: int = 200,
  project_root: str | None = None,
)
```

Returns the saved structure snapshot: file and symbol counts, languages,
directories, entry points, and symbol kinds. The bounded file tree is off by
default; set `include_tree=true` when you need it. Call this instead of walking
an unfamiliar repository.

### `memory_history`

```
memory_history(
  limit: int = 8,
  kind: str | None = None,
  project_root: str | None = None,
)
```

Returns recent events and index runs. `kind` is a prefix filter such as
`project`, `index`, `structure`, or `memory`. Useful for resuming after a
context reset.

### `memory_index_project`

```
memory_index_project(project_root: str | None = None)
```

Requests an incremental refresh explicitly. Most tools already refresh
automatically, so this is mainly for diagnostics or after a large external
change.

## Categories

Categories are normalized before storage. Aliases map to a small durable
vocabulary, and unknown values are preserved (up to 64 characters).

| Category | Use for | Default importance |
| --- | --- | --- |
| `decision` | A choice and its rationale. | 0.90 |
| `architecture` | System structure, boundaries, data flow. | 0.90 |
| `pitfall` | A trap, gotcha, or non-obvious failure mode. | 0.80 |
| `bug` | A confirmed defect. | 0.80 |
| `fix` | A verified fix and why it works. | 0.80 |
| `discovery` | A useful finding about the codebase. | 0.75 |
| `convention` | A team or project rule. | 0.75 |
| `unresolved` | Known work that remains. | 0.60 |
| `todo` | A concrete follow-up. | 0.55 |
| `progress` | Task status. | 0.35 |
| `note` | General note. | 0.40 |

Aliases include `adr`/`choice` → `decision`, `gotcha`/`trap` → `pitfall`,
`bugfix` → `fix`, `lesson`/`insight`/`finding` → `discovery`, `open`/
`blocker`/`next` → `unresolved`, `task`/`summary`/`log` → `progress`, and
`style` → `convention`.

## Recommended agent behavior

- Call `memory_begin_task` once at the start, before listing or reading files.
- Treat the returned `project_root` and `shared_workspace` as a correctness
  check. Fix a mismatch before saving memories.
- Use `memory_search` for a quick lookup, `memory_get_context` for a budgeted
  pack, and `memory_search_code` when only code is relevant.
- Open only the line ranges cited by results. Do not re-read a whole file to
  find one symbol.
- Save durable decisions immediately; do not wait until the end if the context
  might be lost.
- Correct with `memory_update`; delete with `memory_forget`. Do not save a
  contradicting duplicate.
- Call `memory_finish_task` even when the task failed, recording the blocker as
  `unresolved` and the verified lesson as a `pitfall` or `discovery`.
- Never save passwords, API keys, tokens, private keys, secrets, personal data,
  or raw environment values.

## Token budget guidance

| Situation | Suggested call |
| --- | --- |
| Start of task | `memory_begin_task(query="...")` with the defaults |
| Quick symbol or phrase lookup | `memory_search(query="...")` with the defaults |
| Only need paths and lines | `memory_search(..., response_format="locations")` |
| Prior decisions only | `memory_recall(query="...")` with the defaults |
| Deep dive on one subsystem | `memory_get_context(query="...", limit=4)` after a focused query |
| Need exact implementation | `memory_search_code(..., include_content=true)` for one or two hits |

These calls return compact text by default with intentionally small result caps.
Large `max_tokens` values do not make retrieval smarter; they only allow more
material into the response. Start small and ask a narrower question if the pack
is truncated. Use `response_format="json"` only when a client needs the full
structured envelope.
