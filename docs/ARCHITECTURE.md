# Architecture

## Design goals

1. **One local knowledge store:** multiple projects and MCP server processes share a single SQLite database on the device.
2. **Project isolation by default:** code, symbols, and memories are scoped to a registered project. Only explicitly global memories cross project boundaries.
3. **Incremental work:** a SHA-256 digest determines whether a file needs to be parsed again.
4. **Evidence before inference:** retrieved code includes a relative path and line range; memory results retain their category and timestamps.
5. **Small agent responses:** context retrieval is bounded by a configurable approximate token budget.
6. **No required model runtime:** indexing and lexical retrieval work without a network connection or an LLM.

## Runtime flow

~~~text
AI agent
   │ MCP (stdio) or CLI
   ▼
Agent Memory API
   ├── Project registry
   ├── Incremental indexer
   │     ├── filesystem + .gitignore filters
   │     ├── SHA-256 change detection
   │     ├── chunks + symbol extraction
   │     └── imports + local dependency edges
   ├── Retrieval
   │     ├── FTS5 code search
   │     ├── symbol search
   │     ├── memory recall
   │     └── bounded context pack
   ▼
Shared SQLite database (WAL)
~~~

## Project resolution

A server launched with an explicit `--root` serves that checkout. A shared server cannot infer a project from its own launch directory, so every tool call resolves a project in this order:

1. an explicit `project_root` argument or a prior `memory_use_project` selection;
2. the MCP client's `roots/list` workspace roots;
3. the configured `--root` when it is a real checkout;
4. the nearest process working directory containing a project marker;
5. the installer's shared workspace, returned with a warning.

Explicit selections are sticky for the MCP session. The resolver caches successful `roots/list` responses briefly to avoid a protocol round-trip on every call, and caches an unsupported-roots failure so clients without the capability do not pay for a request that cannot succeed.

## File watching

The optional watcher polls supported project-file metadata (modification time, size, and inode where available). When the snapshot changes, it invokes the existing SHA-256 incremental indexer. Metadata is only a change trigger: content hashes remain the source of truth for deciding which files need reparsing. Polling avoids platform-specific watcher dependencies and missed-event complexity, at the cost of configurable detection latency and periodic filesystem traversal.

The MCP server does not index on the protocol handshake path. The first task tool call performs an incremental refresh in a worker thread and starts a per-project watcher; subsequent calls reuse the watcher. Transient indexing errors are reported and retried instead of killing the watcher.

## Storage model

- **projects** stores canonical project roots, display names, last-use times, and index timestamps.
- **files** stores indexed file metadata and content hashes.
- **chunks** stores overlapping source excerpts; **chunk_fts** indexes both paths and content.
- **symbols** stores extracted definitions; **symbol_fts** indexes names, qualified names, and signatures.
- **imports** stores import statements extracted from source files.
- **relations** stores local file-to-file import edges when a target can be resolved unambiguously.
- **memories** stores project-scoped or explicitly global knowledge; **memory_fts** makes it searchable.

The schema is versioned with SQLite `user_version` and an initializes-on-open migration step, so existing databases gain new columns without losing projects or memories. The database and its `locks` directory are created with private permissions (`0600`/`0700`) where the platform supports POSIX modes; the database is plaintext SQLite, not encrypted.

All write operations use SQLite transactions. WAL mode allows concurrent readers while keeping writes serialized by SQLite. Indexing additionally takes a per-project lock file next to the database, which serializes refreshes across threads and across independently launched MCP processes.

## Indexing safety

The indexer does not follow symlinks. It skips common dependency/build/cache directories, root and nested .gitignore matches, binary files, oversized files, environment files (except example/template files), and common credential/private-key filenames or extensions. These filters reduce accidental ingestion; they are not a substitute for filesystem permissions or a complete secret scanner.

## Retrieval contract

The get_context(root, query, max_tokens, limit) operation returns a JSON-compatible object containing:

- project identity and original query;
- matching code chunks with paths and line ranges;
- matching extracted symbols and signatures;
- project-specific and explicitly global memories;
- dependency edges connected to the retrieved files;
- token-budget metadata, including estimated output size and truncation status.

The token budget is an approximate character-based guard, not an exact tokenizer. Integrations should still constrain subsequent source reads.

## Current limitations

- Python symbols/imports use the standard-library AST. Other languages use regex-based extraction and therefore have incomplete syntax and scope information.
- Import resolution is heuristic and only records local file edges when a target can be resolved.
- Root and nested .gitignore files are applied conservatively; .git/info/exclude and negation-based re-inclusion across parent ignore files are not yet supported.
- Memory quality controls (deduplication, confidence, expiry, superseding facts, and review workflow) are not implemented yet.
- The optional polling watcher is available; native filesystem event notifications are not implemented.
