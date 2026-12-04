"""Local-first memory and code intelligence for AI agents."""

from .database import Database
from .indexer import index_project
from .retrieval import (
    forget_memory,
    get_context,
    remember,
    search_code,
    search_memories,
    update_memory,
)

__version__ = "0.1.0"

__all__ = [
    "Database",
    "forget_memory",
    "get_context",
    "index_project",
    "remember",
    "search_code",
    "search_memories",
    "update_memory",
]
