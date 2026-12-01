"""Optional MCP adapter. The core engine works without MCP installed."""

from __future__ import annotations

from pathlib import Path

from .database import Database
from .indexer import index_project
from .retrieval import get_context, remember, search_code, search_memories


def run(*, root: str | Path, db_path: str | Path) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - depends on optional package
        raise RuntimeError("Install MCP support with: pip install 'agent-memory[mcp]'") from exc

    database = Database(db_path)
    project_root = Path(root).expanduser().resolve()
    project = database.register_project(project_root)
    if not project["indexed_at"]:
        index_project(database, project_root)
    server = FastMCP("agent-memory")

    @server.tool()
    def memory_get_context(query: str, max_tokens: int = 2000, limit: int = 8) -> dict:
        """Get the most relevant code, symbols, dependencies, and memories for a task."""
        return get_context(database, project_root, query, max_tokens=max_tokens, limit=limit)

    @server.tool()
    def memory_search_code(query: str, limit: int = 8) -> dict:
        """Search indexed source chunks and symbols in the active project."""
        return search_code(database, project_root, query, limit)

    @server.tool()
    def memory_remember(content: str, category: str = "note", global_scope: bool = False) -> dict:
        """Save a durable decision, convention, pitfall, or useful project fact."""
        return remember(database, content, root=None if global_scope else project_root,
                        category=category, source="mcp-agent")

    @server.tool()
    def memory_recall(query: str, limit: int = 8) -> list[dict]:
        """Find previous decisions, lessons, and other saved memories."""
        return search_memories(database, query, project_root, limit)

    @server.tool()
    def memory_index_project() -> dict:
        """Incrementally refresh the active project's index; unchanged files are not reprocessed."""
        database.register_project(project_root)
        return index_project(database, project_root).as_dict()

    @server.tool()
    def memory_status() -> dict:
        """Return index counts and the active project's last indexing time."""
        project = database.get_project(project_root)
        if not project:
            return {"registered": False, "root": str(project_root)}
        with database.connect() as connection:
            counts = {
                "files": connection.execute("SELECT COUNT(*) FROM files WHERE project_id=?", (project["id"],)).fetchone()[0],
                "symbols": connection.execute("SELECT COUNT(*) FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.project_id=?", (project["id"],)).fetchone()[0],
                "memories": connection.execute("SELECT COUNT(*) FROM memories WHERE project_id=? OR project_id IS NULL", (project["id"],)).fetchone()[0],
                "dependencies": connection.execute("SELECT COUNT(*) FROM relations WHERE project_id=?", (project["id"],)).fetchone()[0],
            }
        return {"registered": True, "project": project, "counts": counts}

    server.run(transport="stdio")
