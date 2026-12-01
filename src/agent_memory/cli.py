"""Command-line interface for the local Agent Memory engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .watcher import watch_project

from .config import database_path
from .database import Database
from .indexer import index_project
from .retrieval import get_context, remember, search_code, search_memories


def _json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _database(args) -> Database:
    return Database(database_path(args.db))


def _root(args) -> Path:
    return Path(getattr(args, "root", None) or Path.cwd()).expanduser().resolve()


def _handle_init(args) -> int:
    project = _database(args).register_project(_root(args), args.name)
    _json({"registered": True, "project": project, "next": "agent-memory index"})
    return 0


def _handle_index(args) -> int:
    database = _database(args)
    database.register_project(_root(args), args.name)
    result = index_project(database, _root(args), max_file_bytes=args.max_file_bytes)
    _json(result.as_dict())
    return 0


def _handle_search(args) -> int:
    database = _database(args)
    result = search_code(database, _root(args), args.query, args.limit)
    memories = search_memories(database, args.query, _root(args), args.limit)
    _json({**result, "memories": memories})
    return 0


def _handle_context(args) -> int:
    _json(get_context(_database(args), _root(args), args.query, max_tokens=args.max_tokens, limit=args.limit))
    return 0


def _handle_remember(args) -> int:
    root = _root(args) if args.scope == "project" else None
    _json(remember(_database(args), args.content, root=root, category=args.category, source="cli"))
    return 0


def _handle_recall(args) -> int:
    _json(search_memories(_database(args), args.query, _root(args), args.limit))
    return 0


def _handle_status(args) -> int:
    database = _database(args)
    root = _root(args)
    project = database.get_project(root)
    if not project:
        _json({"registered": False, "root": str(root), "database": str(database.path)})
        return 1
    with database.connect() as connection:
        counts = {
            "files": connection.execute("SELECT COUNT(*) FROM files WHERE project_id=?", (project["id"],)).fetchone()[0],
            "symbols": connection.execute(
                "SELECT COUNT(*) FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.project_id=?", (project["id"],)
            ).fetchone()[0],
            "memories": connection.execute(
                "SELECT COUNT(*) FROM memories WHERE project_id=? OR project_id IS NULL", (project["id"],)
            ).fetchone()[0],
            "dependencies": connection.execute("SELECT COUNT(*) FROM relations WHERE project_id=?", (project["id"],)).fetchone()[0],
        }
    _json({"registered": True, "project": project, "counts": counts, "database": str(database.path)})
    return 0


def _handle_watch(args) -> int:
    database = _database(args)
    root = _root(args)
    database.register_project(root, args.name)

    def report(result: dict) -> None:
        _json({"event": "index_updated", **result})

    print(f"Watching {root} (interval: {args.interval}s). Press Ctrl+C to stop.", file=sys.stderr)
    try:
        watch_project(database, root, interval=args.interval, on_index=report)
    except KeyboardInterrupt:
        print("Stopped watching.", file=sys.stderr)
    return 0


def _handle_mcp(args) -> int:
    try:
        from .mcp_server import run
    except ImportError:
        print("MCP support is optional. Install it with: pip install 'agent-memory[mcp]'", file=sys.stderr)
        return 2
    try:
        run(root=_root(args), db_path=database_path(args.db))
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-memory",
        description="Local-first project memory and code intelligence shared by AI agents.",
    )
    parser.add_argument("--db", help="Override the shared SQLite database path (or set AGENT_MEMORY_DB).")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_project_options(command):
        command.add_argument("--root", default=".", help="Project directory (default: current directory).")
        command.add_argument("--name", help="Optional display name for the project.")

    init_parser = subparsers.add_parser("init", help="Register the current project in the shared local database.")
    add_project_options(init_parser)
    init_parser.set_defaults(handler=_handle_init)

    index_parser = subparsers.add_parser("index", help="Index project files and update only changed files.")
    add_project_options(index_parser)
    index_parser.add_argument("--max-file-bytes", type=int, default=1_000_000)
    index_parser.set_defaults(handler=_handle_index)

    search_parser = subparsers.add_parser("search", help="Search indexed code, symbols, and memories.")
    search_parser.add_argument("query")
    search_parser.add_argument("--root", default=".")
    search_parser.add_argument("--limit", type=int, default=8)
    search_parser.set_defaults(handler=_handle_search)

    context_parser = subparsers.add_parser("context", help="Build a compact context pack for an agent task.")
    context_parser.add_argument("query")
    context_parser.add_argument("--root", default=".")
    context_parser.add_argument("--max-tokens", type=int, default=2_000)
    context_parser.add_argument("--limit", type=int, default=8)
    context_parser.set_defaults(handler=_handle_context)

    memory_parser = subparsers.add_parser("remember", help="Store a project-scoped or global memory.")
    memory_parser.add_argument("content")
    memory_parser.add_argument("--category", default="note")
    memory_parser.add_argument("--scope", choices=("project", "global"), default="project")
    memory_parser.add_argument("--root", default=".")
    memory_parser.set_defaults(handler=_handle_remember)

    recall_parser = subparsers.add_parser("recall", help="Search saved memories.")
    recall_parser.add_argument("query")
    recall_parser.add_argument("--root", default=".")
    recall_parser.add_argument("--limit", type=int, default=8)
    recall_parser.set_defaults(handler=_handle_recall)

    status_parser = subparsers.add_parser("status", help="Show index and memory status for this project.")
    status_parser.add_argument("--root", default=".")
    status_parser.set_defaults(handler=_handle_status)

    watch_parser = subparsers.add_parser("watch", help="Watch project files and refresh the index when they change.")
    add_project_options(watch_parser)
    watch_parser.add_argument("--interval", type=float, default=1.0, help="Polling interval in seconds (minimum 0.2).")
    watch_parser.set_defaults(handler=_handle_watch)

    mcp_parser = subparsers.add_parser("mcp", help="Run the MCP server over stdio.")
    mcp_parser.add_argument("--root", default=".")
    mcp_parser.set_defaults(handler=_handle_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
