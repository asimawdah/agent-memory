# Token efficiency

Agent context is finite, and most of it is wasted in two predictable ways:

1. reading whole files to find one function or decision;
2. re-discovering project facts that a previous session already learned.

Amom addresses both. It returns coordinates and evidence instead of whole files,
and it keeps durable knowledge in a store that every connected agent can query.

Amom does not call a model to summarize or embed content. All ranking and
trimming are deterministic and local. That keeps results reproducible and avoids
turning retrieval into another token expense.

## The retrieval contract

Every successful code result carries enough information to act without reading
the file:

```json
{
  "path": "src/auth/service.py",
  "language": "python",
  "start_line": 42,
  "end_line": 55,
  "snippet": "def validate_token(token):\n    ...",
  "score": 12.4
}
```

The agent can open exactly lines 42–55, or ask a narrower follow-up. It does not
need to read `service.py` end to end to learn where validation lives.

Symbol results are even smaller:

```json
{
  "name": "validate_token",
  "qualified_name": "AuthService.validate_token",
  "kind": "function",
  "path": "src/auth/service.py",
  "start_line": 42,
  "end_line": 55,
  "signature": "def validate_token(self, token: str) -> Claims:",
  "score": 16.1
}
```

## Query analysis

Natural-language queries are not passed to FTS5 unchanged.

- The query is truncated to 2,000 characters.
- Tokens are extracted from words, paths, and identifiers.
- CamelCase and snake_case identifiers are split, so `AuthService` also
  contributes `Auth` and `Service`, and `login_user` contributes `login` and
  `user`.
- The original token is kept before its parts so an exact symbol lookup still
  outranks a partial match.
- Common English stopwords are removed. The full identifier is kept even when
  one of its parts is a common word, so `is_ready` still contributes `is_ready`
  and `ready`.
- Single-character terms are discarded except `x` and `y`.
- At most 16 terms are used.
- The FTS query is a quoted `OR` expression, so special FTS syntax in user input
  cannot break the query.

This makes `auth service` find `AuthService`, and `login_user` find
`loginUser`, without an embedding model.

## Ranking

### Code

Chunk ranking starts from SQLite FTS5 BM25, then adds a small boost for query
terms that appear in the file path. Results are sorted by score and diversified
so one file cannot fill the result list: at most two chunks per path.

### Symbols

Symbol ranking uses BM25 over the qualified name and signature, plus:

- a large boost for an exact case-insensitive name match;
- a smaller boost for a name that starts with a term of at least three
  characters;
- a small boost for classes.

At most three symbols from one path are returned.

### Memories

Memory ranking is deliberately not pure text relevance:

```text
score = bm25 relevance
      + freshness      (decays over 30 days, weight 1.5)
      + importance     (0.0–1.0, weight 2.0)
      + category boost (for decisions, pitfalls, fixes, ...)
      + access count   (capped, 0.05 each)
```

Durable categories outrank progress notes. A recently confirmed pitfall outranks
a stale status update even when both match the query. Recalled memories increment
an access counter, but the boost is capped so popular memories cannot drown out
a better textual match.

Ranked memories are trimmed to 600 characters by default. A memory that was
trimmed reports `content_truncated: true`.

## Snippets

Indexed chunks are up to 80 lines. Returning eight complete chunks can burn
thousands of tokens before the agent has learned anything precise.

For each matching chunk, Amom finds the first line containing a query term and
returns a window around it:

- up to 14 lines by default;
- up to 900 characters by default;
- the window is centred with roughly one third of the lines before the match;
- the exact `start_line` and `end_line` are returned;
- `include_content: true` returns the full chunk and its chunk line range when
  the caller explicitly needs it.

Memory snippets use a smaller default: 600 characters for recall, 500 for the
combined `memory_search` tool, and the CLI's `--max-chars` value for search.

## Context packs

`memory_begin_task`, `memory_get_context`, and `amom context` build a single
object containing:

- a structure summary;
- matching code snippets;
- matching symbols;
- ranked memories;
- dependency edges touching the retrieved files;
- the latest four project events;
- a short usage hint;
- budget metadata.

The pack is serialized to JSON and compared with `max_tokens × 4` characters.
When it is too large, Amom removes material deterministically:

1. dependency edges that no longer connect two retained files;
2. the largest remaining item among files, memories, symbols, dependencies, and
   recent events, one at a time;
3. any remaining disconnected dependencies.

The response reports `estimated_chars`, `estimated_tokens`, and `truncated`.
This is a guardrail, not an exact tokenizer. Four characters per token is a
reasonable estimate for English and source code, but it can undercount dense
punctuation, CJK text, or generated code.

## Structure snapshots

Agents often spend their first thousand tokens discovering what kind of project
they are in: languages, directories, entry points, and where the code lives.

Amom builds a structure snapshot after indexing and stores it. The task-start
summary includes:

- file, symbol, and line counts;
- the top six languages with file and line counts;
- the top six directories with file and symbol counts;
- up to eight entry points and manifests;
- the six most common symbol kinds;
- the snapshot time and structure hash.

Snapshots are only rewritten when the structure hash changes, and the latest 20
are retained. `memory_project_structure` can return a bounded file tree when the
agent needs more detail; `amom structure --no-tree` omits it.

## Memory hygiene

A memory store that only grows becomes a token liability. Amom applies three
controls:

### Near-duplicate merging

When saving, exact and near-duplicate memories in the same scope are detected
using normalized token sets. A candidate merges when its length ratio is within
0.75–1.35 and its Jaccard similarity is at least 0.92. The newer text wins, tags
are merged, and the higher importance is kept.

### In-place correction

`memory_update` edits a memory without creating a second version. This is the
right tool for a changed decision or a corrected root cause. Contradictory
duplicates are a retrieval bug, not extra knowledge.

### Pruning

`amom prune` previews stale `progress` and `note` memories older than 90 days by
default. It never selects decisions, architecture notes, conventions, pitfalls,
discoveries, or unresolved work unless the caller names those categories
explicitly. Deletion requires `--apply`.

## Task lifecycle optimization

### Start

```
memory_begin_task(query="fix token refresh race", max_tokens=2000)
```

The response orients the agent before it lists files. The query should describe
the task, not repeat the repository name.

### During work

| Need | Tool |
| --- | --- |
| Quick phrase or symbol lookup | `memory_search` |
| Code only | `memory_search_code` |
| Prior decisions and lessons | `memory_recall` |
| Deeper subsystem context | `memory_get_context` |
| Repository shape | `memory_project_structure` |
| What changed recently | `memory_history` |

### Finish

```
memory_finish_task(
  summary="Fixed the refresh race by serializing token renewal.",
  decisions=["Token renewal is serialized per session."],
  pitfalls=["The old code refreshed tokens outside the session lock."],
)
```

The response returns IDs and categories, not the saved text. Echoing the same
content back into the context window would spend the tokens that the tool is
meant to save.

## Recommended budgets

| Task type | `max_tokens` | `limit` | `max_chars` |
| --- | --- | --- | --- |
| Orient in a familiar project | 1000–1500 | 5 | 600 |
| Normal feature work | 1500–2000 | 8 | 900 |
| Unfamiliar subsystem | 2500–3000 | 8–10 | 900 |
| Precise implementation lookup | n/a | 3–5 | 900 |
| Memory-only recall | n/a | 5 | 400 |

Start smaller than you think you need. If the pack is truncated, ask a narrower
question rather than raising the budget. A smaller, better-targeted pack is
usually more useful than a large one.

## Anti-patterns

- Reading an entire file after a snippet already cites the exact lines.
- Calling `memory_get_context` repeatedly with the same broad query; refine it
  instead.
- Setting `include_content: true` for every search. Use it for one or two hits
  that you will actually inspect.
- Saving progress narration every few minutes. Save durable facts and use
  `memory_finish_task` for the task summary.
- Saving a corrected decision as a second memory instead of updating the first.
- Raising `max_tokens` to compensate for a vague query.
- Treating `estimated_tokens` as billing-grade. It is a budgeting hint.

## Measuring

The context pack reports its own estimate:

```bash
amom context "token refresh" --max-tokens 1500 | jq '.limits'
```

```json
{
  "max_tokens": 1500,
  "snippet_chars": 900,
  "note": "Token count is an estimate; keep source reads bounded.",
  "estimated_chars": 5312,
  "estimated_tokens": 1328,
  "truncated": false
}
```

Use `truncated` and `estimated_tokens` to compare queries, not to predict a
provider's invoice. The real win is not reading files that retrieval already
located.

## Limits

- Retrieval is lexical, not semantic. A query must share terms with the indexed
  content or a saved memory. Paraphrases with no shared vocabulary will miss.
- Symbol extraction is AST-based for Python and regex-based for other languages.
  It is a navigation aid, not a compiler-grade index.
- Import edges are heuristic and only recorded when a local target resolves
  unambiguously.
- Snippets can cut through a multi-line construct. The returned line range lets
  the agent open the surrounding code deliberately.
- The token estimate can undercount non-English text and dense syntax.
- Very large monorepos may hit the default file limit; raise it deliberately and
  expect a larger index.
