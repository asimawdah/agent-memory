# Contributing

Contributions are welcome: bug reports, tests, documentation, retrieval
improvements, and new agent integrations.

## Development setup

```bash
git clone https://github.com/asimawdah/amom.git
cd amom
python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev,mcp]"
```

The `mcp` extra is required for the MCP test suite. The base package does not
require it.

Run the checks:

```bash
pytest
ruff check src tests
python benchmarks/token_efficiency.py
```

The benchmark builds a temporary project and prints JSON, v0.3 compact, current
minimal compact, and locations response sizes. Compact should stay far below
JSON; if metadata creeps back into the renderer or item caps rise, the reduction
drops quickly.

Build the distributions:

```bash
python -m pip install build
python -m build
```

The wheel contains `py.typed` and the `amom` package. Verify the CLI from the
built artifact in a clean environment if you changed packaging:

```bash
python -m venv /tmp/amom-wheel-test
/tmp/amom-wheel-test/bin/pip install dist/*.whl
/tmp/amom-wheel-test/bin/amom --version
```

## Test suite

| File | Covers |
| --- | --- |
| `tests/test_database.py` | Schema, migrations, project registration, history, memory metadata. |
| `tests/test_indexer.py` | File discovery, gitignore/exclude handling, chunks, incremental updates, runs, events, snapshots. |
| `tests/test_engine.py` | End-to-end library behavior. |
| `tests/test_retrieval.py` | Code and memory search, snippets, token budgets, deduplication, pruning. |
| `tests/test_search.py` | Query analysis, category normalization, snippets, token helpers. |
| `tests/test_structure.py` | Structure summaries and snapshot behavior. |
| `tests/test_projects.py` | Workspace root resolution and process-directory fallback. |
| `tests/test_watcher.py` | Polling, change detection, error survival. |
| `tests/test_cli.py` | Commands, auto-registration, install/uninstall/doctor, JSON output. |
| `tests/test_installer.py` | Agent matrix, JSON/JSONC/TOML merging, backups, idempotency, uninstall. |
| `tests/test_mcp_server.py` | Tool behavior through the SDK's in-memory transport. |

Tests use `tmp_path` and must not touch the real home directory, database, or
agent configuration. Use `AMOM_HOME` and `AMOM_DB` only inside tests that
exercise the installer or CLI.

When fixing a bug, add a regression test that fails before the fix. When adding
a feature, test the public behavior rather than private helpers.

## Code style

- Python 3.11+ syntax, with `from __future__ import annotations` in modules that
  use modern annotations.
- Type hints on public functions and non-obvious internal ones.
- Ruff with `E4`, `E7`, `E9`, `F`, `I`, `UP`, and `B`; line length 100.
- Deterministic output: sort collections before returning or printing them.
- Local-first: do not add a network call to indexing, retrieval, or storage.
- Keep agent-facing responses compact. Token efficiency is a product
  requirement, not an optimization.

Prefer explicit code over clever abstractions. The core modules are intentionally
small and dependency-light.

## Architecture map

| Module | Responsibility |
| --- | --- |
| `config.py` | Paths, safety limits, environment overrides, ignored paths. |
| `database.py` | Schema, migrations, projects, memories, runs, snapshots, events. |
| `indexer.py` | Filesystem walk, ignore rules, chunking, symbols, imports, relations. |
| `search.py` | Query analysis, FTS query building, snippets, categories, similarity. |
| `retrieval.py` | Code/memory search, context packs, memory quality controls. |
| `structure.py` | Structure snapshots and compact summaries. |
| `projects.py` | MCP project resolution and workspace roots. |
| `watcher.py` | Polling refresh loop. |
| `cli.py` | Command-line surface and auto-registration. |
| `installer.py` | Agent matrix, config merging, instructions, doctor, uninstall. |
| `mcp_server.py` | FastMCP tools and index coordinator. |
| `locks.py` | Cross-process per-project index locks. |

See [ARCHITECTURE.md](ARCHITECTURE.md) for the storage model and request flow.

## Changing the schema

1. Bump `SCHEMA_VERSION` in `database.py`.
2. Add the new table or column to `_create_schema`.
3. Add a migration branch in `_migrate` for the previous version.
4. Use `_ensure_column` for columns so concurrent processes can migrate safely.
5. Add a test that opens a database at the previous version and verifies data is
   preserved.
6. Update [ARCHITECTURE.md](ARCHITECTURE.md) and [CHANGELOG.md](../CHANGELOG.md).

Migrations are forward-only. Never rewrite or delete user data in a migration
without an explicit, documented backup step.

## Changing retrieval

Retrieval changes affect token cost and answer quality. Keep these invariants:

- Results carry a path and exact line range.
- Snippets default to a bounded window, not a whole chunk.
- Only the first file hit carries a snippet; later hits are cheap locations.
- Compact output caps files, symbols, and memories per response.
- `include_content` remains an explicit opt-in.
- Context packs respect `max_tokens` and report whether they were truncated.
- Near-duplicate memories merge instead of accumulating.
- Ranking is deterministic for the same database and query.

Add tests for the ranking signal and the size bound, not only the happy path.
If you change a response field, keep the change backward compatible when
possible and document it in the changelog.

## Adding an agent

Most integrations only need a new `AgentSpec` entry in `installer.py`:

1. Read the client's official documentation for its **user-level** MCP format.
2. Add an `AgentSpec` with a stable ID, display name, format, path(s), binary
   names, instruction file, native command (if reliable), and docs URL.
3. Add format handling in `_json_target` and `build_entry` if the shape is new.
4. Add install/uninstall/status tests.
5. Add the client to the table in [INSTALL.md](INSTALL.md#supported-agents).
6. Verify the entry launches `amom mcp` with no `--root`.

Do not infer a configuration format from another client. Do not overwrite an
entire config. Do not write project-local configuration for a global install.

## Installer rules

- Merge one server entry; preserve unrelated settings.
- Validate before writing; refuse to overwrite an unparseable file.
- Back up once, write atomically, and keep file permissions private where
  possible.
- Do not write `--root` for a user-level server.
- Keep instruction blocks inside the `<!-- amom:begin -->` /
  `<!-- amom:end -->` markers so uninstall is precise.
- Document comment loss for JSONC rewrites.

## Security

- Never log database contents, memory contents, tokens, or credentials.
- Do not add a new network dependency to the core path.
- New ignore rules should be conservative and tested.
- Do not weaken the unsafe-root guard without an explicit opt-in.
- Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Documentation

- User-facing behavior belongs in `README.md` or `docs/`.
- Keep examples copy-pasteable and consistent with the current CLI.
- Use fenced code blocks with a language where possible.
- Update links when adding or renaming documents.
- The changelog is for users, not a commit log. Describe impact.

## Commits and pull requests

- Keep changes focused; split unrelated refactors.
- Write imperative commit subjects, for example `fix: preserve gitignore
  negations` or `docs: document agent setup`.
- Include tests and documentation with behavior changes.
- Run `pytest` and `ruff check src tests` before opening a pull request.
- Describe the problem, the approach, and how you verified it.
- Call out migrations, configuration changes, and token-cost changes explicitly.

## Releases

1. Update `version` in `pyproject.toml` and `__version__` in
   `src/amom/__init__.py`.
2. Move the changelog entries from `Unreleased` to the new version.
3. Run the full test suite and build.
4. Tag the release and publish the artifacts.
5. Verify installation from PyPI with `uv tool install "amom[mcp]"` and run
   `amom doctor`.
