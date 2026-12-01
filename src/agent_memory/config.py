"""Application paths and safe defaults."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_path

APP_NAME = "agent-memory"
DEFAULT_DATA_DIR = Path(user_data_path(APP_NAME, appauthor=False))
DEFAULT_DATABASE_PATH = DEFAULT_DATA_DIR / "database" / "agent-memory.sqlite3"

# Generated output, dependencies, and caches are not useful source context.
IGNORED_DIRECTORIES = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__",
    "node_modules", "vendor", "build", "dist", "target", ".dart_tool",
    ".next", ".nuxt", ".turbo", ".expo", ".firebase", "coverage", "htmlcov",
    "Pods", "out", ".gradle", ".idea", ".pytest_cache", ".mypy_cache", ".ruff_cache",
}
IGNORED_FILE_NAMES = {
    ".env", ".env.local", ".env.production", "id_rsa", "id_ed25519",
    "credentials.json", "secrets.json", "service-account.json",
}
IGNORED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".jks"}
DEFAULT_MAX_FILE_BYTES = 1_000_000
DEFAULT_CHUNK_LINES = 80
DEFAULT_CHUNK_OVERLAP = 12


def database_path(override: str | Path | None = None) -> Path:
    """Return the shared local database path, honoring an explicit override."""
    raw = override or os.environ.get("AGENT_MEMORY_DB")
    return Path(raw).expanduser() if raw else DEFAULT_DATABASE_PATH
