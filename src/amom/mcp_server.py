"""MCP adapter with automatic project detection and task-lifecycle tools."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

import anyio
from mcp.server.fastmcp import Context, FastMCP

from . import __version__
from .config import allow_unsafe_root, is_shared_workspace, is_unsafe_project_root
from .database import Database
from .indexer import index_project
from .projects import ProjectResolver, ResolvedProject
from .render import normalize_format, render_context, render_recall, render_search
from .retrieval import (
    forget_memory,
    get_context,
    remember,
    search_code,
    search_memories,
    update_memory,
)
from .structure import get_structure, structure_from_index, structure_summary
from .watcher import watch_project

logger = logging.getLogger(__name__)

# Compact responses deliberately use smaller snippets than the library
# defaults.  The renderer enforces a second, hard character budget.
_COMPACT_SNIPPET_CHARS = 320
_COMPACT_MEMORY_CHARS = 260
_COMPACT_LINES = 6
_JSON_SNIPPET_CHARS = 900
_JSON_LINES = 12


class IndexCoordinator:
    """Serialize indexing per project and keep one watcher per project alive."""

    def __init__(self, database: Database):
        self._database = database
        self._guard = Lock()
        self._locks: dict[str, Lock] = {}
        self._watchers: dict[str, Event] = {}

    def _lock_for(self, root: str | Path) -> Lock:
        key = str(Path(root).expanduser().resolve())
        with self._guard:
            return self._locks.setdefault(key, Lock())

    def ensure_indexed(self, root: str | Path, *, trigger: str = "mcp") -> dict:
        root = Path(root).expanduser().resolve()
        lock = self._lock_for(root)
        with lock:
            self._database.register_project(root)
            return index_project(self._database, root, trigger=trigger).as_dict()

    def start_watcher(
        self,
        root: str | Path,
        *,
        interval: float = 2.0,
    ) -> bool:
        root = Path(root).expanduser().resolve()
        key = str(root)
        with self._guard:
            if key in self._watchers:
                return False
            stop = Event()
            self._watchers[key] = stop
            lock = self._locks.setdefault(key, Lock())

        def on_error(exc: Exception) -> None:
            logger.warning("Index watcher for %s failed: %s", root, exc)

        def run() -> None:
            try:
                watch_project(
                    self._database,
                    root,
                    interval=interval,
                    stop_event=stop,
                    on_error=on_error,
                    index_lock=lock,
                )
            except Exception as exc:  # noqa: BLE001 - never crash the MCP process
                logger.warning("Index watcher for %s stopped: %s", root, exc)
            finally:
                with self._guard:
                    self._watchers.pop(key, None)

        Thread(
            target=run,
            name=f"amom-watcher-{root.name}",
            daemon=True,
        ).start()
        return True

    def stop(self) -> None:
        with self._guard:
            stops = list(self._watchers.values())
            self._watchers.clear()
        for stop in stops:
            stop.set()


@dataclass
class ServerRuntime:
    server: FastMCP
    coordinator: IndexCoordinator

    def close(self) -> None:
        self.coordinator.stop()


def _project_payload(resolved: ResolvedProject, **extra: Any) -> dict:
    payload = resolved.as_dict()
    payload.update(extra)
    if resolved.shared_workspace:
        payload["warning"] = (
            "This MCP server resolved the shared installer workspace, not the "
            "project you are working on. Pass project_root with the absolute "
            "checkout path, call memory_use_project once for this session, or "
            "run the server with --root pointing at the checkout."
        )
    return payload


def build_server(
    *,
    database: Database,
    root: str | Path,
    watch: bool = True,
    index_interval: float = 2.0,
) -> ServerRuntime:
    """Build an MCP server without running the transport.

    Keeping construction separate from ``run`` makes the project-resolution and
    tool behavior testable through the SDK's in-memory client/server transport.
    """
    project_root = Path(root).expanduser().resolve()
    if not project_root.is_dir():
        raise NotADirectoryError(f"Project directory does not exist: {project_root}")
    if is_unsafe_project_root(project_root) and not allow_unsafe_root():
        raise ValueError(
            "Refusing to run the MCP server against a home directory or "
            "filesystem root. Point --root at a project checkout, or omit "
            "--root to detect the client's workspace automatically."
        )
    resolver = ProjectResolver(database, project_root)
    coordinator = IndexCoordinator(database)
    server = FastMCP(
        "amom",
        instructions=(
            "Local project memory. Call memory_begin_task at the start of every "
            "coding task and memory_finish_task at the end of every meaningful "
            "task. Retrieval tools return compact text by default; use "
            "response_format='locations' for paths and lines only, or 'json' "
            "only for programmatic access. If a tool reports the shared "
            "workspace or the wrong project, call memory_use_project with the "
            "absolute checkout path once, then continue. Never save secrets, "
            "credentials, personal data, or transient narration."
        ),
    )

    async def resolve(
        project_root_arg: str | None, ctx: Context | None
    ) -> ResolvedProject:
        resolved = await resolver.resolve(project_root_arg, ctx)
        if (
            watch
            and not resolved.shared_workspace
            and not is_unsafe_project_root(resolved.root)
        ):
            coordinator.start_watcher(resolved.root, interval=index_interval)
        return resolved

    def ensure_index(resolved: ResolvedProject, *, trigger: str = "task") -> None:
        # The shared workspace is an installer fallback, not a real checkout.
        # It stays registered so retrieval can answer safely, but is never
        # indexed: there is nothing useful there and it would pollute history.
        if resolved.shared_workspace:
            return
        coordinator.ensure_indexed(resolved.root, trigger=trigger)

    @server.tool()
    async def memory_begin_task(
        query: str = "",
        ctx: Context | None = None,
        max_tokens: int = 1500,
        limit: int = 6,
        include_content: bool = False,
        response_format: str = "compact",
        project_root: str | None = None,
    ) -> Any:
        """START EVERY coding task here. Detect the active project, register it if new, refresh the index incrementally, and return a compact context pack: structure, relevant snippets, symbols, dependencies, memories, and recent history. Pass a short task query, or omit it to receive structure and recent context only. response_format: compact (default, smallest), locations (paths and lines only), or json (full structured payload)."""
        resolved = await resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="task")
        )
        format_value = normalize_format(response_format)
        if include_content and format_value != "json":
            # Full chunks defeat the compact budget; keep the explicit request
            # intact by returning the structured payload instead.
            format_value = "json"
        compact = format_value != "json"
        context = get_context(
            database,
            resolved.root,
            query,
            max_tokens=max_tokens,
            limit=limit,
            include_content=include_content,
            max_chars=_COMPACT_SNIPPET_CHARS if compact else _JSON_SNIPPET_CHARS,
            max_lines=_COMPACT_LINES if compact else _JSON_LINES,
        )
        payload = _project_payload(resolved, **context)
        if format_value == "json":
            return payload
        return render_context(
            payload,
            detail=format_value,
            max_chars=max(800, max_tokens * 4),
        )

    @server.tool()
    async def memory_finish_task(
        summary: str,
        ctx: Context | None = None,
        decisions: list[str] | None = None,
        discoveries: list[str] | None = None,
        pitfalls: list[str] | None = None,
        unresolved: list[str] | None = None,
        project_root: str | None = None,
    ) -> dict:
        """END EVERY meaningful coding task with this tool. Save only durable, reusable knowledge learned during the task: decisions, architecture discoveries, verified fixes, pitfalls, and unresolved work. Do not save routine narration, temporary state, secrets, or guesses."""
        resolved = await resolve(project_root, ctx)
        groups = [
            ("progress", summary),
            ("decision", *(decisions or [])),
            ("discovery", *(discoveries or [])),
            ("pitfall", *(pitfalls or [])),
            ("unresolved", *(unresolved or [])),
        ]
        saved: list[dict[str, Any]] = []
        seen: set[str] = set()
        for category, *items in groups:
            for item in items:
                value = item.strip()
                if not value or value in seen:
                    continue
                seen.add(value)
                memory = remember(
                    database,
                    value,
                    root=resolved.root,
                    category=category,
                    source="mcp-agent",
                )
                # Returning the full content again would waste the tokens the
                # tool is supposed to save. The id is enough for later edits.
                saved.append(
                    {
                        "id": memory["id"],
                        "category": memory["category"],
                        "deduplicated": memory["deduplicated"],
                    }
                )
        return _project_payload(
            resolved,
            saved=saved,
            count=len(saved),
        )

    @server.tool()
    async def memory_get_context(
        query: str,
        ctx: Context | None = None,
        max_tokens: int = 1500,
        limit: int = 6,
        include_content: bool = False,
        response_format: str = "compact",
        project_root: str | None = None,
    ) -> Any:
        """Retrieve a compact context pack for a focused follow-up lookup. Snippets and memories are trimmed to the token budget; set include_content=true only when the full indexed chunk is required. response_format: compact (default), locations, or json."""
        resolved = await resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="task")
        )
        format_value = normalize_format(response_format)
        if include_content and format_value != "json":
            # Full chunks defeat the compact budget; keep the explicit request
            # intact by returning the structured payload instead.
            format_value = "json"
        compact = format_value != "json"
        context = get_context(
            database,
            resolved.root,
            query,
            max_tokens=max_tokens,
            limit=limit,
            include_content=include_content,
            max_chars=_COMPACT_SNIPPET_CHARS if compact else _JSON_SNIPPET_CHARS,
            max_lines=_COMPACT_LINES if compact else _JSON_LINES,
        )
        payload = _project_payload(resolved, **context)
        if format_value == "json":
            return payload
        return render_context(
            payload,
            detail=format_value,
            max_chars=max(800, max_tokens * 4),
        )

    @server.tool()
    async def memory_search_code(
        query: str,
        ctx: Context | None = None,
        limit: int = 5,
        include_content: bool = False,
        response_format: str = "compact",
        project_root: str | None = None,
    ) -> Any:
        """Search indexed code and symbols. Returns match-centred snippets with exact line ranges by default. response_format: compact (default), locations (paths and lines only), or json."""
        resolved = await resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="task")
        )
        format_value = normalize_format(response_format)
        if include_content and format_value != "json":
            # Full chunks defeat the compact budget; keep the explicit request
            # intact by returning the structured payload instead.
            format_value = "json"
        compact = format_value != "json"
        result = search_code(
            database,
            resolved.root,
            query,
            limit,
            include_content=include_content,
            max_chars=_COMPACT_SNIPPET_CHARS if compact else _JSON_SNIPPET_CHARS,
            max_lines=_COMPACT_LINES if compact else _JSON_LINES,
        )
        payload = _project_payload(resolved, **result)
        if format_value == "json":
            return payload
        return render_search(payload, detail=format_value)

    @server.tool()
    async def memory_remember(
        content: str,
        ctx: Context | None = None,
        category: str = "note",
        tags: list[str] | None = None,
        importance: float | None = None,
        global_scope: bool = False,
        project_root: str | None = None,
    ) -> dict:
        """Save a durable decision, convention, pitfall, or useful project fact. Near-duplicates merge automatically. Never save secrets or transient narration."""
        resolved = await resolve(project_root, ctx)
        memory = remember(
            database,
            content,
            root=None if global_scope else resolved.root,
            category=category,
            source="mcp-agent",
            tags=tags,
            importance=importance,
        )
        return _project_payload(resolved, memory=memory, global_scope=global_scope)

    @server.tool()
    async def memory_update(
        memory_id: int,
        content: str,
        ctx: Context | None = None,
        category: str | None = None,
        tags: list[str] | None = None,
        importance: float | None = None,
        global_scope: bool = False,
        project_root: str | None = None,
    ) -> dict:
        """Correct an existing memory in place, keeping its id. The category is preserved unless a new one is supplied. Use global_scope=true only for a global memory."""
        resolved = await resolve(project_root, ctx)
        memory = update_memory(
            database,
            memory_id,
            content,
            root=None if global_scope else resolved.root,
            category=category,
            global_scope=global_scope,
            tags=tags,
            importance=importance,
        )
        return _project_payload(resolved, memory=memory)

    @server.tool()
    async def memory_forget(
        memory_id: int,
        ctx: Context | None = None,
        global_scope: bool = False,
        project_root: str | None = None,
    ) -> dict:
        """Delete a wrong or obsolete memory. Project memories require the active project; pass global_scope=true for a global memory."""
        resolved = await resolve(project_root, ctx)
        result = forget_memory(
            database,
            memory_id,
            root=None if global_scope else resolved.root,
            global_only=global_scope,
        )
        return _project_payload(resolved, **result)

    @server.tool()
    async def memory_use_project(
        project_root: str,
        ctx: Context | None = None,
    ) -> dict:
        """Pin this MCP session to a project checkout and register/index it. Use this once when memory_begin_task reports the shared workspace instead of your current project."""
        resolved = await resolver.resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="mcp")
        )
        return _project_payload(resolved, registered=True)

    @server.tool()
    def memory_projects() -> dict:
        """List every project registered in the shared local database."""
        projects = database.list_projects()
        return {"projects": projects, "count": len(projects)}

    @server.tool()
    async def memory_recall(
        query: str,
        ctx: Context | None = None,
        limit: int = 5,
        max_chars: int = 260,
        response_format: str = "compact",
        project_root: str | None = None,
    ) -> Any:
        """Find previous decisions, lessons, and other saved memories. Ranking favors durable categories, freshness, and frequently recalled facts. response_format: compact (default), locations, or json."""
        resolved = await resolve(project_root, ctx)
        format_value = normalize_format(response_format)
        memories = search_memories(
            database,
            query,
            resolved.root,
            limit,
            max_chars=max_chars if format_value != "json" else max(max_chars, 600),
        )
        payload = _project_payload(resolved, memories=memories, count=len(memories))
        if format_value == "json":
            return payload
        return render_recall(
            memories,
            project=resolved.project.get("name"),
            detail=format_value,
            warning=payload.get("warning"),
        )

    @server.tool()
    async def memory_search(
        query: str,
        ctx: Context | None = None,
        limit: int = 5,
        include_content: bool = False,
        response_format: str = "compact",
        project_root: str | None = None,
    ) -> Any:
        """One compact search across code, symbols, and memories. Prefer this over separate calls when you need a quick answer without a full context pack. response_format: compact (default), locations (paths and lines only), or json."""
        resolved = await resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="task")
        )
        format_value = normalize_format(response_format)
        if include_content and format_value != "json":
            # Full chunks defeat the compact budget; keep the explicit request
            # intact by returning the structured payload instead.
            format_value = "json"
        compact = format_value != "json"
        code = search_code(
            database,
            resolved.root,
            query,
            limit,
            include_content=include_content,
            max_chars=_COMPACT_SNIPPET_CHARS if compact else _JSON_SNIPPET_CHARS,
            max_lines=_COMPACT_LINES if compact else _JSON_LINES,
        )
        memories = search_memories(
            database,
            query,
            resolved.root,
            limit,
            max_chars=_COMPACT_MEMORY_CHARS if compact else 600,
        )
        payload = _project_payload(
            resolved,
            files=code["files"],
            symbols=code["symbols"],
            memories=memories,
            returned=len(code["files"]) + len(code["symbols"]) + len(memories),
        )
        if format_value == "json":
            return payload
        return render_search(payload, detail=format_value)

    @server.tool()
    async def memory_project_structure(
        ctx: Context | None = None,
        include_tree: bool = True,
        max_entries: int = 200,
        project_root: str | None = None,
    ) -> dict:
        """Return the indexed project structure: languages, directories, entry points, and an optional bounded file tree. Call this instead of walking the repository at the start of an unfamiliar task."""
        resolved = await resolve(project_root, ctx)
        await anyio.to_thread.run_sync(
            lambda: ensure_index(resolved, trigger="task")
        )
        project = database.get_project(resolved.root)
        if not project:
            return _project_payload(resolved, registered=False)
        structure = structure_from_index(
            database, project["id"], max_tree_entries=max_entries
        )
        payload = structure_summary(structure, limit=20) or {}
        payload["tree"] = structure.get("tree", []) if include_tree else []
        return _project_payload(resolved, structure=payload, registered=True)

    @server.tool()
    async def memory_history(
        ctx: Context | None = None,
        limit: int = 15,
        kind: str | None = None,
        project_root: str | None = None,
    ) -> dict:
        """Return recent project history: registrations, index runs, structure snapshots, and memory changes. Useful for resuming work after a context reset."""
        resolved = await resolve(project_root, ctx)
        project = database.get_project(resolved.root)
        if not project:
            return _project_payload(resolved, registered=False, events=[])
        events = database.list_events(project["id"], limit=limit, kind=kind)
        runs = database.list_runs(project["id"], limit=min(limit, 10))
        return _project_payload(
            resolved,
            registered=True,
            events=events,
            runs=runs,
            count=len(events),
        )

    @server.tool()
    async def memory_index_project(
        ctx: Context | None = None,
        project_root: str | None = None,
    ) -> dict:
        """Manually request an incremental project index refresh."""
        resolved = await resolve(project_root, ctx)
        result = await anyio.to_thread.run_sync(
            lambda: coordinator.ensure_indexed(resolved.root, trigger="mcp")
        )
        return _project_payload(resolved, **result)

    @server.tool()
    async def memory_status(
        ctx: Context | None = None,
        project_root: str | None = None,
    ) -> dict:
        """Return index counts, memory health, structure summary, and the active project's last indexing time."""
        resolved = await resolve(project_root, ctx)
        project = database.get_project(resolved.root)
        if not project:
            return _project_payload(
                resolved, registered=False, root=str(resolved.root)
            )
        counts = database.project_counts(project["id"])
        memory_stats = database.memory_stats(project["id"])
        structure = get_structure(database, project["id"])
        return _project_payload(
            resolved,
            registered=True,
            version=__version__,
            status={
                "project": project,
                "counts": counts,
                "memory_stats": memory_stats,
                "structure": structure_summary(structure),
            },
            counts=counts,
        )

    return ServerRuntime(server=server, coordinator=coordinator)


def run(*, root: str | Path, db_path: str | Path) -> None:
    database = Database(db_path)
    project_root = Path(root).expanduser().resolve()
    if not project_root.is_dir():
        raise NotADirectoryError(f"Project directory does not exist: {project_root}")
    runtime = build_server(database=database, root=project_root)
    if not is_shared_workspace(project_root) and not is_unsafe_project_root(project_root):
        runtime.coordinator.start_watcher(project_root)
    try:
        runtime.server.run(transport="stdio")
    finally:
        runtime.close()
