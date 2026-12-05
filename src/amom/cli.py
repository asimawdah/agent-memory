"""Command-line interface for the local Amom engine."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .config import SHARED_WORKSPACE_DIR, database_path
from .database import Database
from .indexer import index_project
from .installer import (
    agent_specs,
    agent_status,
    install_agents,
    uninstall_agents,
)
from .installer import doctor as run_doctor
from .render import render_context, render_recall, render_search
from .retrieval import (
    forget_memory,
    get_context,
    prune_memories,
    remember,
    search_code,
    search_memories,
    update_memory,
)
from .structure import (
    build_structure,
    get_structure,
    save_structure,
    structure_summary,
)
from .watcher import watch_project


def _json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _database(args) -> Database:
    return Database(database_path(args.db))


def _root(args) -> Path:
    return Path(getattr(args, "root", None) or Path.cwd()).expanduser().resolve()


def _ensure_project(
    database: Database,
    root: Path,
    *,
    index: bool = True,
    trigger: str = "cli",
) -> tuple[dict, bool, dict | None]:
    """Register and, for a new or never-indexed project, index it immediately.

    This is the "the path already has a project" guarantee: a developer can
    point any command at a checkout and Amom creates the project, saves its
    structure snapshot, and records the first history entry without a separate
    ``init`` step.
    """
    project = database.get_project(root)
    created = project is None
    result = None
    if created:
        project = database.register_project(root)
    if index and (created or not project.get("indexed_at")):
        result = index_project(database, root, trigger=trigger)
        project = database.get_project(root)
    return project, created, None if result is None else result.as_dict()


def _handle_init(args) -> int:
    database = _database(args)
    root = _root(args)
    project = database.register_project(root, args.name)
    result = None
    if not args.no_index:
        result = index_project(
            database,
            root,
            max_file_bytes=args.max_file_bytes,
            max_files=args.max_files,
            trigger="cli",
        )
        project = database.get_project(root)
    structure = get_structure(database, project["id"])
    _json(
        {
            "registered": True,
            "project": project,
            "index": None if result is None else result.as_dict(),
            "structure": structure_summary(structure),
            "next": "amom status",
        }
    )
    return 0


def _handle_index(args) -> int:
    database = _database(args)
    root = _root(args)
    database.register_project(root, args.name)
    result = index_project(
        database,
        root,
        max_file_bytes=args.max_file_bytes,
        max_files=args.max_files,
        trigger="cli",
    )
    _json(result.as_dict())
    return 0


def _handle_search(args) -> int:
    database = _database(args)
    root = _root(args)
    _ensure_project(database, root)
    format_value = "json" if args.include_content else args.format
    compact = format_value != "json"
    result = search_code(
        database,
        root,
        args.query,
        args.limit,
        include_content=args.include_content,
        max_chars=200 if compact else args.max_chars,
        max_lines=4 if compact else 12,
    )
    memories = search_memories(
        database,
        args.query,
        root,
        args.limit,
        max_chars=160 if compact else args.max_chars,
    )
    payload = {**result, "memories": memories}
    if format_value == "json":
        _json(payload)
    else:
        print(render_search(payload, detail=format_value))
    return 0


def _handle_context(args) -> int:
    database = _database(args)
    root = _root(args)
    _ensure_project(database, root)
    format_value = "json" if args.include_content else args.format
    compact = format_value != "json"
    pack = get_context(
        database,
        root,
        args.query,
        max_tokens=args.max_tokens,
        limit=args.limit,
        include_content=args.include_content,
        max_chars=200 if compact else args.max_chars,
        max_lines=4 if compact else 12,
    )
    if format_value == "json":
        _json(pack)
    else:
        print(
            render_context(
                pack,
                detail=format_value,
                max_chars=max(600, args.max_tokens * 4),
            )
        )
    return 0


def _handle_remember(args) -> int:
    database = _database(args)
    if args.scope == "project":
        root = _root(args)
        _ensure_project(database, root)
    else:
        root = None
    _json(
        remember(
            database,
            args.content,
            root=root,
            category=args.category,
            source="cli",
            tags=args.tag,
            importance=args.importance,
        )
    )
    return 0


def _handle_update(args) -> int:
    _json(
        update_memory(
            _database(args),
            args.memory_id,
            args.content,
            root=None if args.global_scope else _root(args),
            category=args.category,
            global_scope=args.global_scope,
            tags=args.tag,
            importance=args.importance,
        )
    )
    return 0


def _handle_forget(args) -> int:
    result = forget_memory(
        _database(args),
        args.memory_id,
        root=None if args.global_scope else _root(args),
        global_only=args.global_scope,
    )
    _json(result)
    return 0


def _handle_recall(args) -> int:
    database = _database(args)
    root = _root(args)
    project, _, _ = _ensure_project(database, root)
    compact = args.format != "json"
    memories = search_memories(
        database,
        args.query,
        root,
        args.limit,
        max_chars=160 if compact else args.max_chars,
    )
    if args.format == "json":
        _json(memories)
    else:
        print(
            render_recall(
                memories,
                project=project.get("name") if project else root.name,
                detail=args.format,
            )
        )
    return 0


def _handle_projects(args) -> int:
    projects = _database(args).list_projects()
    _json({"projects": projects, "count": len(projects)})
    return 0


def _handle_status(args) -> int:
    database = _database(args)
    root = _root(args)
    project = database.get_project(root)
    if not project:
        _json(
            {
                "registered": False,
                "root": str(root),
                "database": str(database.path),
                "next": "amom init",
            }
        )
        return 1
    counts = database.project_counts(project["id"])
    structure = get_structure(database, project["id"])
    _json(
        {
            "registered": True,
            "version": __version__,
            "project": project,
            "counts": counts,
            "memory_stats": database.memory_stats(project["id"]),
            "structure": structure_summary(structure),
            "database": str(database.path),
        }
    )
    return 0


def _handle_structure(args) -> int:
    database = _database(args)
    root = _root(args)
    project, _, _ = _ensure_project(database, root)
    structure = get_structure(database, project["id"])
    if structure is None:
        structure = save_structure(
            database,
            project["id"],
            force=True,
            max_tree_entries=args.max_entries,
        ) or build_structure(
            database, project["id"], max_tree_entries=args.max_entries
        )
    payload = structure_summary(structure, limit=args.limit) or {}
    if args.tree:
        payload["tree"] = structure.get("tree", [])
    _json(payload)
    return 0


def _handle_history(args) -> int:
    database = _database(args)
    root = _root(args)
    project, _, _ = _ensure_project(database, root)
    events = database.list_events(project["id"], limit=args.limit, kind=args.kind)
    runs = database.list_runs(project["id"], limit=min(args.limit, 10))
    _json(
        {
            "project": project["name"],
            "project_root": project["root"],
            "events": events,
            "runs": runs,
            "count": len(events),
        }
    )
    return 0


def _handle_watch(args) -> int:
    database = _database(args)
    root = _root(args)
    database.register_project(root, args.name)

    def report(result: dict) -> None:
        _json({"event": "index_updated", **result})

    def report_error(exc: Exception) -> None:
        print(f"warning: index refresh failed: {exc}", file=sys.stderr)

    print(f"Watching {root} (interval: {args.interval}s). Press Ctrl+C to stop.", file=sys.stderr)
    try:
        watch_project(
            database,
            root,
            interval=args.interval,
            on_index=report,
            on_error=report_error,
        )
    except KeyboardInterrupt:
        print("Stopped watching.", file=sys.stderr)
    return 0


def _handle_install(args) -> int:
    if args.list:
        from .installer import resolve_server_command

        _json(
            {
                "agents": agent_status(),
                "server_command": resolve_server_command(),
            }
        )
        return 0
    if (
        not args.dry_run
        and importlib.util.find_spec("mcp") is None
        and not args.server_command
        and not os.environ.get("AMOM_SERVER_COMMAND")
    ):
        print(
            "error: MCP support is not installed in this environment. "
            "Install 'amom[mcp]', pass --server-command for an environment that "
            "has it, or use --dry-run to inspect the intended changes.",
            file=sys.stderr,
        )
        return 2
    agents = None if args.all else args.agent
    report = install_agents(
        agents=agents,
        command=args.server_command,
        dry_run=args.dry_run,
        force=args.force or args.all,
        use_native=args.native,
        instructions=not args.no_instructions,
    )
    _json(report)
    return 0 if not report["failed"] else 1


def _handle_uninstall(args) -> int:
    report = uninstall_agents(
        agents=None if args.all else args.agent,
        dry_run=args.dry_run,
    )
    _json(report)
    return 0 if not report.get("failed") else 1


def _handle_doctor(args) -> int:
    report = run_doctor(db_path=database_path(args.db))
    _json(report)
    if args.strict and not report["ok"]:
        return 1
    return 0


def _handle_prune(args) -> int:
    root = None if args.scope == "global" else _root(args)
    result = prune_memories(
        _database(args),
        root=root,
        older_than_days=args.older_than_days,
        categories=args.category,
        include_global=args.include_global,
        dry_run=not args.apply,
    )
    _json(result)
    return 0


def _handle_mcp(args) -> int:
    try:
        from .mcp_server import run
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on installation
        if exc.name != "mcp":
            raise
        print(
            "MCP support is optional. Install it with: pip install 'amom[mcp]'",
            file=sys.stderr,
        )
        return 2
    if args.root:
        root = Path(args.root).expanduser().resolve()
    else:
        # No explicit root means "follow the client workspace". The shared
        # workspace is only a last-resort identity and is never indexed
        # automatically.
        root = SHARED_WORKSPACE_DIR
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        run(root=root, db_path=database_path(args.db))
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="amom",
        description="Local-first project memory and code intelligence shared by AI agents.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--db",
        help="Override the shared SQLite database path (or set AMOM_DB).",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db",
        default=argparse.SUPPRESS,
        help="Override the shared SQLite database path (also accepted after the command).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_project_options(command):
        command.add_argument(
            "--root", default=".", help="Project directory (default: current directory)."
        )
        command.add_argument("--name", help="Optional display name for the project.")

    init_parser = subparsers.add_parser(
        "init",
        help="Register a project, index it, and save its structure and history.",
        parents=[common],
    )
    add_project_options(init_parser)
    init_parser.add_argument(
        "--no-index",
        action="store_true",
        help="Register only; do not index or save a structure snapshot yet.",
    )
    init_parser.add_argument("--max-file-bytes", type=int, default=1_000_000)
    init_parser.add_argument("--max-files", type=int, default=50_000)
    init_parser.set_defaults(handler=_handle_init)

    index_parser = subparsers.add_parser(
        "index",
        help="Index project files and update only changed files.",
        parents=[common],
    )
    add_project_options(index_parser)
    index_parser.add_argument("--max-file-bytes", type=int, default=1_000_000)
    index_parser.add_argument("--max-files", type=int, default=50_000)
    index_parser.set_defaults(handler=_handle_index)

    search_parser = subparsers.add_parser(
        "search",
        help="Search indexed code, symbols, and memories.",
        parents=[common],
    )
    search_parser.add_argument("query")
    search_parser.add_argument("--root", default=".")
    search_parser.add_argument("--limit", type=int, default=8)
    search_parser.add_argument("--max-chars", type=int, default=900)
    search_parser.add_argument(
        "--include-content",
        action="store_true",
        help="Include the full indexed chunk instead of a compact snippet.",
    )
    search_parser.add_argument(
        "--format",
        choices=("json", "compact", "locations"),
        default="json",
        help="json (default), compact text, or locations only (cheapest).",
    )
    search_parser.set_defaults(handler=_handle_search)

    context_parser = subparsers.add_parser(
        "context",
        help="Build a compact context pack for an agent task.",
        parents=[common],
    )
    context_parser.add_argument("query")
    context_parser.add_argument("--root", default=".")
    context_parser.add_argument("--max-tokens", type=int, default=2_000)
    context_parser.add_argument("--limit", type=int, default=8)
    context_parser.add_argument("--max-chars", type=int, default=900)
    context_parser.add_argument(
        "--include-content",
        action="store_true",
        help="Include full indexed chunks instead of compact snippets.",
    )
    context_parser.add_argument(
        "--format",
        choices=("json", "compact", "locations"),
        default="json",
        help="json (default), compact text, or locations only (cheapest).",
    )
    context_parser.set_defaults(handler=_handle_context)

    memory_parser = subparsers.add_parser(
        "remember",
        help="Store a project-scoped or global memory.",
        parents=[common],
    )
    memory_parser.add_argument("content")
    memory_parser.add_argument("--category", default="note")
    memory_parser.add_argument("--scope", choices=("project", "global"), default="project")
    memory_parser.add_argument("--tag", action="append", default=None)
    memory_parser.add_argument("--importance", type=float, default=None)
    memory_parser.add_argument("--root", default=".")
    memory_parser.set_defaults(handler=_handle_remember)

    update_parser = subparsers.add_parser(
        "update",
        help="Correct an existing memory in place.",
        parents=[common],
    )
    update_parser.add_argument("memory_id", type=int)
    update_parser.add_argument("content")
    update_parser.add_argument(
        "--category",
        default=None,
        help="New category. Default: keep the current category.",
    )
    update_parser.add_argument("--tag", action="append", default=None)
    update_parser.add_argument("--importance", type=float, default=None)
    update_parser.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Update a global memory instead of a project memory.",
    )
    update_parser.add_argument("--root", default=".")
    update_parser.set_defaults(handler=_handle_update)

    forget_parser = subparsers.add_parser(
        "forget",
        help="Delete a wrong or obsolete memory.",
        parents=[common],
    )
    forget_parser.add_argument("memory_id", type=int)
    forget_parser.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Delete a global memory instead of a project memory.",
    )
    forget_parser.add_argument("--root", default=".")
    forget_parser.set_defaults(handler=_handle_forget)

    recall_parser = subparsers.add_parser(
        "recall", help="Search saved memories.", parents=[common]
    )
    recall_parser.add_argument("query")
    recall_parser.add_argument("--root", default=".")
    recall_parser.add_argument("--limit", type=int, default=8)
    recall_parser.add_argument("--max-chars", type=int, default=600)
    recall_parser.add_argument(
        "--format",
        choices=("json", "compact", "locations"),
        default="json",
        help="json (default), compact text, or locations only (cheapest).",
    )
    recall_parser.set_defaults(handler=_handle_recall)

    projects_parser = subparsers.add_parser(
        "projects",
        help="List registered projects and their index counts.",
        parents=[common],
    )
    projects_parser.set_defaults(handler=_handle_projects)

    status_parser = subparsers.add_parser(
        "status",
        help="Show index, memory, and structure status for this project.",
        parents=[common],
    )
    status_parser.add_argument("--root", default=".")
    status_parser.set_defaults(handler=_handle_status)

    structure_parser = subparsers.add_parser(
        "structure",
        help="Show the saved project structure snapshot.",
        parents=[common],
    )
    structure_parser.add_argument("--root", default=".")
    structure_parser.add_argument("--max-entries", type=int, default=200)
    structure_parser.add_argument("--limit", type=int, default=6)
    structure_parser.add_argument(
        "--no-tree", dest="tree", action="store_false", help="Omit the file tree."
    )
    structure_parser.set_defaults(tree=True, handler=_handle_structure)

    history_parser = subparsers.add_parser(
        "history",
        help="Show project registration, index, snapshot, and memory events.",
        parents=[common],
    )
    history_parser.add_argument("--root", default=".")
    history_parser.add_argument("--limit", type=int, default=20)
    history_parser.add_argument("--kind", default=None)
    history_parser.set_defaults(handler=_handle_history)

    watch_parser = subparsers.add_parser(
        "watch",
        help="Watch project files and refresh the index when they change.",
        parents=[common],
    )
    add_project_options(watch_parser)
    watch_parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Polling interval in seconds (minimum 0.2).",
    )
    watch_parser.set_defaults(handler=_handle_watch)

    install_parser = subparsers.add_parser(
        "install",
        help="Configure Amom for installed AI coding agents.",
        parents=[common],
    )
    install_parser.add_argument(
        "--agent",
        action="append",
        choices=[spec.id for spec in agent_specs()],
        help="Agent to configure; repeat for several. Default: all detected.",
    )
    install_parser.add_argument(
        "--all",
        action="store_true",
        help="Configure every supported agent, even ones not detected.",
    )
    install_parser.add_argument(
        "--list", action="store_true", help="List supported agents and their status."
    )
    install_parser.add_argument(
        "--force",
        action="store_true",
        help="Configure selected agents even when they are not detected.",
    )
    install_parser.add_argument(
        "--dry-run", action="store_true", help="Report changes without writing files."
    )
    install_parser.add_argument(
        "--native",
        action="store_true",
        help="Prefer each agent's native CLI (claude mcp add, codex mcp add, ...).",
    )
    install_parser.add_argument(
        "--no-instructions",
        action="store_true",
        help="Configure MCP only; do not add the global instruction block.",
    )
    install_parser.add_argument(
        "--server-command",
        default=None,
        help="Override the command agents should launch (e.g. 'uvx --from amom[mcp] amom mcp').",
    )
    install_parser.set_defaults(handler=_handle_install)

    uninstall_parser = subparsers.add_parser(
        "uninstall",
        help="Remove Amom from agent configurations and instruction files.",
        parents=[common],
    )
    uninstall_parser.add_argument(
        "--agent",
        action="append",
        choices=[spec.id for spec in agent_specs()],
        help="Agent to clean; repeat for several. Default: all.",
    )
    uninstall_parser.add_argument(
        "--all", action="store_true", help="Clean every supported agent (default)."
    )
    uninstall_parser.add_argument("--dry-run", action="store_true")
    uninstall_parser.set_defaults(handler=_handle_uninstall)

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Diagnose the environment, database, MCP dependency, and agent setup.",
        parents=[common],
    )
    doctor_parser.add_argument(
        "--strict", action="store_true", help="Exit non-zero when warnings are present."
    )
    doctor_parser.set_defaults(handler=_handle_doctor)

    prune_parser = subparsers.add_parser(
        "prune",
        help="Preview or delete stale low-value memories.",
        parents=[common],
    )
    prune_parser.add_argument("--root", default=".")
    prune_parser.add_argument(
        "--scope",
        choices=("project", "global"),
        default="project",
        help="Prune the active project or global memories.",
    )
    prune_parser.add_argument("--older-than-days", type=int, default=90)
    prune_parser.add_argument(
        "--category", action="append", default=None, help="Category to prune."
    )
    prune_parser.add_argument(
        "--include-global",
        action="store_true",
        help="Also prune global memories while pruning a project.",
    )
    prune_parser.add_argument(
        "--apply", action="store_true", help="Delete matches (default is a dry run)."
    )
    prune_parser.set_defaults(handler=_handle_prune)

    mcp_parser = subparsers.add_parser(
        "mcp", help="Run the MCP server over stdio.", parents=[common]
    )
    mcp_parser.add_argument(
        "--root",
        default=None,
        help=(
            "Project checkout to serve. Omit to detect the client's workspace "
            "roots or process directory automatically."
        ),
    )
    mcp_parser.set_defaults(handler=_handle_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
