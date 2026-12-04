"""Application paths, safety limits, and safe defaults."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_path

APP_NAME = "amom"
DEFAULT_DATA_DIR = Path(user_data_path(APP_NAME, appauthor=False))
DEFAULT_DATABASE_PATH = DEFAULT_DATA_DIR / "database" / "amom.sqlite3"

# The installer may create a single shared MCP server rooted here. It is not a
# real project; project-scoped requests must use the client's workspace roots or
# an explicit project path instead.
SHARED_WORKSPACE_DIR = DEFAULT_DATA_DIR / "workspace"

# Generated output, dependencies, caches, and agent state are not useful source
# context. Hidden agent state is also excluded because it can contain tokens,
# credentials, and private prompts.
IGNORED_DIRECTORIES = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__",
    "node_modules", "vendor", "build", "dist", "target", ".dart_tool",
    ".next", ".nuxt", ".turbo", ".expo", ".firebase", "coverage", "htmlcov",
    "Pods", "out", ".gradle", ".idea", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    # Local tool state and credential stores.
    ".cache", ".config", ".local", ".ssh", ".gnupg", ".aws", ".azure",
    ".kube", ".docker", ".npm", ".pnpm-store", ".yarn", ".rustup", ".cargo",
    ".conda", ".jupyter", ".vscode-server", ".cursor-server",
    # Build systems and generated artifacts that are frequently huge.
    ".build", ".swiftpm", "DerivedData", ".terraform", ".serverless",
    ".angular", ".svelte-kit", ".parcel-cache", ".webpack",
}
IGNORED_FILE_NAMES = {
    ".env", ".env.local", ".env.production", ".env.development",
    ".git-credentials", ".netrc", ".pgpass", "id_rsa", "id_ed25519",
    "credentials.json", "secrets.json", "service-account.json",
    "auth.json", "token.json",
}
IGNORED_SUFFIXES = {
    ".pem", ".key", ".p12", ".pfx", ".keystore", ".jks",
    # Local databases and lock-protected state can contain private records.
    ".sqlite", ".sqlite3", ".db", ".db3",
}
DEFAULT_MAX_FILE_BYTES = 1_000_000
DEFAULT_MAX_FILES = 50_000
DEFAULT_CHUNK_LINES = 80
DEFAULT_CHUNK_OVERLAP = 12

# Escape hatch for intentionally indexing a home directory or filesystem root.
ALLOW_UNSAFE_ROOT_ENV = "AMOM_ALLOW_UNSAFE_ROOT"
PROJECT_ROOT_ENV = "AMOM_PROJECT_ROOT"
LEGACY_ALLOW_UNSAFE_ROOT_ENV = "AGENT_MEMORY_ALLOW_UNSAFE_ROOT"
LEGACY_PROJECT_ROOT_ENV = "AGENT_MEMORY_PROJECT_ROOT"
LEGACY_DATABASE_ENV = "AGENT_MEMORY_DB"


def database_path(override: str | Path | None = None) -> Path:
    """Return the shared local database path, honoring an explicit override."""
    raw = override or os.environ.get("AMOM_DB") or os.environ.get(LEGACY_DATABASE_ENV)
    return Path(raw).expanduser() if raw else DEFAULT_DATABASE_PATH


def env_project_root() -> Path | None:
    """Return the explicit project root supplied through the environment."""
    raw = os.environ.get(PROJECT_ROOT_ENV) or os.environ.get(LEGACY_PROJECT_ROOT_ENV)
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path.resolve() if path.exists() else path


def is_shared_workspace(root: str | Path) -> bool:
    """True when ``root`` is the installer's catch-all workspace directory."""
    try:
        return Path(root).expanduser().resolve() == SHARED_WORKSPACE_DIR.resolve()
    except OSError:
        return False


def is_unsafe_project_root(root: str | Path) -> bool:
    """Reject filesystem roots and home directories as project roots.

    Indexing either would crawl enormous unrelated trees and could ingest
    private files outside the project the developer intended to share.
    """
    try:
        path = Path(root).expanduser().resolve()
    except OSError:
        return True
    return path == Path(path.anchor) or path == Path.home().resolve()


def allow_unsafe_root() -> bool:
    """Whether the developer explicitly opted into indexing an unsafe root."""
    value = os.environ.get(ALLOW_UNSAFE_ROOT_ENV) or os.environ.get(
        LEGACY_ALLOW_UNSAFE_ROOT_ENV
    )
    return (value or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
