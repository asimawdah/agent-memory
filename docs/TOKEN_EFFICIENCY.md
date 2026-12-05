# Token efficiency

Agent context is finite, and most of it is wasted in two predictable ways:

1. reading whole files to find one function or decision;
2. re-discovering project facts that a previous session already learned.

Amom addresses both. It returns coordinates and evidence instead of whole files,
and it keeps durable knowledge in a store that every connected agent can query.

Amom does not call a model to summarize or embed content. All ranking and
trimming are deterministic and local. That keeps results reproducible and avoids
turning retrieval into another token expense.

## Minimal responses by default

An MCP client reads text, not a Python object. Serializing a result as JSON
spends tokens on key names, braces, quotes, and repeated project metadata before
the agent sees any evidence. The five retrieval tools therefore return compact
plain text by default:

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

Prefixes are stable and cheap to read: `F` file, `S` symbol, `M` memory,
`D` dependency, `E` event, `!` warning. The header carries the project name and
result counts. Only the first file hit carries a snippet; the rest are exact
path/line locations. A symbol already covered by a rendered file range is not
repeated. Every renderer also has a hard character budget, so a response cannot
grow with repository size, match count, or memory length.

`response_format="locations"` is the cheapest useful mode. It returns only
coordinates and identifiers:

```text
# amom:checkout · 2f 2s 1m
F src/auth/service.py:42-55
F src/auth/middleware.py:18-21
S validate_token function src/auth/service.py:42
M #41 decision: Tokens are validated in middleware.
```

Measured with `python benchmarks/token_efficiency.py` on a synthetic 9-file
project. All formats see the same six-result payload, so the table isolates
formatting and caps; real MCP defaults also request fewer results.

| Call | JSON | v0.3 compact | v0.4 minimal | Locations |
| --- | ---: | ---: | ---: | ---: |
| `memory_search` | 6,739 chars / ~1,685 tokens | 1,610 / ~403 | 579 / ~145 (64% below v0.3) | 332 / ~83 (95% below JSON) |
| `memory_begin_task` | 7,613 / ~1,904 | 1,712 / ~428 | 803 / ~201 (53% below v0.3) | 556 / ~139 (93% below JSON) |

On Amom's own repository, current MCP compact responses typically measure about
250–500 characters (~65–125 tokens) for `memory_search` and 475–620 characters
(~120–155 tokens) for `memory_begin_task`, depending on the query.
`response_format="json"` remains available for programmatic clients. The CLI
exposes the same choice as `--format compact|locations|json`.

## The retrieval contract

Every successful code result carries enough information to act without reading
the file: a relative path, an exact line range, and a small snippet centred on
the match. The agent can open exactly those lines, or ask a narrower follow-up.
It does not need to read `service.py` end to end to learn where validation
lives.

Compact mode gives a snippet to the first file hit only: up to 4 lines and 200
characters. The remaining hits are path/line locations. JSON mode uses up to 12
lines and 900 characters per hit and adds `language`, `score`, and the full
envelope fields. Symbol results carry the qualified name, kind, path, line, and
a short signature in compact mode; JSON mode adds the end line and score.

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

Ranked memories are trimmed to 160 characters in compact responses and 600
characters in JSON responses. Compact search responses include at most two
memories; `memory_recall` shows three. A memory that was trimmed reports
`content_truncated: true` in JSON mode; compact mode marks the cut with `…`.

## Snippets

Indexed chunks are up to 80 lines. Returning eight complete chunks can burn
thousands of tokens before the agent has learned anything precise.

For each matching chunk, Amom finds the first line containing a query term and
returns a window around it:

- compact MCP responses: first hit only, up to 4 lines and 200 characters;
- JSON and library responses: up to 12 lines and 900 characters;
- the window is centred with roughly one third of the lines before the match;
- the exact `start_line` and `end_line` are returned;
- `include_content: true` returns the full chunk and its chunk line range when
  the caller explicitly needs it.

The renderer can trim a snippet again to satisfy the response budget. The
reported end line is recomputed from the text that was actually sent, so the
range always matches the evidence.

Memory snippets are similarly bounded: 160 characters in compact MCP
responses, 600 in JSON and library responses, and the CLI's `--max-chars` value
when explicitly set.

## Context packs

`memory_begin_task`, `memory_get_context`, and `amom context` build a single
object containing:

- a structure summary;
- matching code snippets;
- matching symbols;
- ranked memories;
- dependency edges touching the retrieved files;
- recent project events (up to four in JSON, one in compact);
- a short usage hint;
- budget metadata.

For JSON responses the pack is serialized and compared with
`max_tokens × 4` characters. When it is too large, Amom removes material
deterministically:

1. dependency edges that no longer connect two retained files;
2. the largest remaining item among files, memories, symbols, dependencies, and
   recent events, one at a time;
3. any remaining disconnected dependencies.

Compact responses use the same pack, then a second text renderer enforces its
own hard character budget (`max_tokens × 4`, with a floor of 600 characters).
MCP task tools default to `max_tokens=600` and three results. Compact context
shows at most two symbols, two memories, two dependency edges, and one event;
the first file hit carries the only snippet. It adds sections in priority
order — header, query, files, symbols, memories, dependencies, events — and
stops with a trailing `…` when the budget is full. The JSON response reports
`estimated_chars`, `estimated_tokens`, and `truncated`.

This is a guardrail, not an exact tokenizer. Four characters per token is a
reasonable estimate for English and source code, but it can undercount dense
punctuation, CJK text, or generated code. The measured reductions above are
character counts from real responses, so they are directly comparable between
formats.

## Fixed overhead

Retrieval responses are not the only token cost. MCP clients usually send tool
definitions with every request, and many agents load their instruction file at
session start. Both grew as Amom gained features, so they are part of the
default budget:

| Overhead | 0.3 | 0.4 |
| --- | ---: | ---: |
| MCP tool definitions (15 tools) | 8,451 chars / ~2,113 tokens | 7,462 / ~1,866 |
| Installed agent instruction block | 1,363 / ~341 | 689 / ~173 |

Tool descriptions are one sentence each and keep the words an agent needs to
choose the right tool. The installed block keeps the lifecycle, safety, and
retrieval-format rules while dropping repetition. Together they remove about
1,660 characters (~415 estimated tokens) of fixed overhead before any retrieval
call is made.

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
are retained. `memory_project_structure` returns the summary by default; pass
`include_tree=true` when the agent needs a bounded file tree. `amom structure
--no-tree` omits the tree on the CLI.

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
memory_begin_task(query="fix token refresh race")
```

The defaults (`max_tokens=600`, `limit=3`, compact) orient the agent before it
lists files. The query should describe the task, not repeat the repository name.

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

| Task type | `max_tokens` | `limit` | Notes |
| --- | --- | --- | --- |
| Default task start | `600` | `3` | The MCP defaults; use them for most tasks. |
| Familiar project, broad question | `600–900` | `3` | A narrower follow-up is cheaper than a larger pack. |
| Unfamiliar subsystem | `1000–1500` | `4–5` | Escalate only after a focused query. |
| Precise implementation lookup | n/a | `2–3` | Prefer `locations`, then open the cited range. |
| Memory-only recall | n/a | `3` | Compact memories are capped at 160 characters. |

Compact snippets are fixed at 200 characters and 4 lines, and compact memories
at 160 characters; `max_chars` only changes JSON recall and non-compact library
calls. Start smaller than you think you need. If the pack is truncated, ask a
narrower question rather than raising the budget. A smaller, better-targeted pack
is usually more useful than a large one.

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
