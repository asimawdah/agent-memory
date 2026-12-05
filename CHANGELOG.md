# Changelog

All notable changes to Amom are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-05

### Added

- Automatic project registration and first indexing for any CLI command or MCP
  tool that touches an unregistered checkout.
- Project structure snapshots with language, directory, entry-point, symbol-kind,
  and bounded-tree summaries, retained across sessions.
- Project history: `project_runs`, `project_snapshots`, and `project_events`
  tables, plus `amom history` and the `memory_history` MCP tool.
- Query analysis for exact identifiers, camelCase/snake_case parts, stopword
  removal, and safe FTS5 OR queries.
- Match-centred code snippets with exact line ranges, result diversification,
  and `include_content` for explicit full-chunk retrieval.
- Quality-aware memory retrieval using importance, tags, freshness, category
  boosts, and recall frequency.
- Near-duplicate memory merging, in-place updates, scoped deletion, and
  `amom prune` for stale low-value memories.
- Token-budgeted context packs with deterministic pruning and estimated
  character/token sizes.
- `memory_search`, `memory_project_structure`, and `memory_history` MCP tools.
- `amom structure`, `amom history`, `amom doctor`, `amom install`,
  `amom uninstall`, and `amom prune` commands.
- Installer support for 18 agents: Claude Code, OpenAI Codex CLI, Gemini CLI,
  OpenCode, Cursor, Windsurf, Cline, Roo Code, Kilo Code, Continue, Zed,
  VS Code / GitHub Copilot, Qwen Code, Amazon Q Developer, Kiro, Factory Droid,
  Crush, and Trae.
- Deterministic JSON, JSONC, and TOML configuration merging with one-time
  backups, atomic writes, optional native CLI setup, and uninstall.
- User-level instruction blocks for clients that support them.
- `py.typed` marker and expanded public library exports.
- Comprehensive documentation set: installation, CLI, MCP tools, configuration,
  token efficiency, architecture, troubleshooting, security, contributing, and a
  one-time agent setup prompt.
- CI coverage for Python 3.11 through 3.14 and a wheel build/install smoke test.

### Changed

- **Schema version 3.** Existing version 1 and 2 databases migrate in place.
  New columns cover file line counts and memory importance, access metadata,
  and tags.
- `amom init` indexes by default. Use `--no-index` for registration only.
- `--db` is accepted before or after any CLI command.
- MCP task-start responses are compact by default. Full chunks require
  `include_content: true`.
- `memory_finish_task` returns saved IDs and categories instead of echoing the
  saved content back into the agent context.
- `amom update` and `memory_update` preserve the existing category unless a new
  category is supplied, so a correction does not silently reclassify a memory.
- MCP servers follow client workspace roots and never index the installer's
  shared workspace automatically.
- History tables are capped per project (200 index runs, 500 events) so a
  long-lived shared database stays bounded.
- The MCP dependency is now an optional extra. Install `amom[mcp]` for agent
  integration; the CLI and library work without it.
- Home directories and filesystem roots are rejected as project roots unless
  `AMOM_ALLOW_UNSAFE_ROOT=1` is set.

### Fixed

- `.gitignore` negation and nested re-inclusion semantics now match Git order.
- `.git/info/exclude` is honored and can be overridden by `.gitignore`
  negations.
- Ignored directories are pruned before descending, avoiding large generated
  trees.
- Truncated index runs no longer delete files that were not scanned.
- Concurrent project registration uses a single UPSERT instead of a racy
  select-then-insert.
- Concurrent schema migration tolerates a duplicate-column race.
- OpenCode configuration uses the current `mcp.servers` shape while preserving
  legacy direct `mcp` server maps.
- Native installer commands receive the resolved server command arguments
  correctly.
- Text decoding and binary-file handling are explicit; unreadable and non-UTF-8
  files are skipped without aborting the index.
- The watcher survives transient indexing errors and retries on the next
  interval.

### Security

- Expanded ignore rules for agent state, credential directories, environment
  files, private keys, and local databases.
- Symlinks are not followed during indexing.
- The installer validates configuration before writing and preserves unrelated
  settings.
- User-level MCP entries omit `--root`, preventing one global server from
  silently serving an unrelated checkout.

### Documentation

- Rewrote the README around the automatic project lifecycle, token efficiency,
  and agent installation.
- Added the full documentation set under `docs/`.
- Documented JSONC comment loss during installer rewrites and the backup/
  restore procedure.

### Compatibility

- Existing databases migrate forward automatically; no manual SQL is required.
- Existing retrieval function calls remain valid. New options are keyword-only
  and default to the previous behavior.
- `amom init` behavior changed: it now indexes unless `--no-index` is passed.
- Projects configured with a fixed `--root` continue to work, but a rootless
  user-level entry is recommended for agents that support workspace roots.

## [0.1.0]

Initial public baseline: local SQLite project memory, incremental code
indexing, FTS5 code and memory search, CLI, MCP server, and the initial README.

[Unreleased]: https://github.com/asimawdah/amom/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/asimawdah/amom/compare/v0.1.0...v0.2.0
