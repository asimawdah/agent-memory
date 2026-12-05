"""Local-first memory and code intelligence for AI agents."""

from .database import Database
from .indexer import index_project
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

__version__ = "0.2.0"

__all__ = [
    "Database",
    "build_structure",
    "forget_memory",
    "get_context",
    "get_structure",
    "index_project",
    "prune_memories",
    "remember",
    "save_structure",
    "search_code",
    "search_memories",
    "structure_summary",
    "update_memory",
]
