"""Cross-process locking for project index refreshes.

Several agents and MCP servers can share one database.  A process-local lock is
not enough: two MCP processes may index the same checkout at the same time and
interleave writes for the same files.  The lock file lives next to the database
so every local integration observes the same lock.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":  # pragma: no cover - exercised on Windows
    import msvcrt
else:
    import fcntl


def lock_directory(database_path: str | Path) -> Path:
    """Return the private directory that holds per-project lock files."""
    directory = Path(database_path).expanduser().parent / "locks"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        try:
            directory.chmod(0o700)
        except OSError:
            pass
    return directory


def project_lock_path(database_path: str | Path, root: str | Path) -> Path:
    """Stable lock file name for a canonical project root."""
    project_root = Path(root).expanduser().resolve()
    digest = hashlib.sha256(str(project_root).encode("utf-8")).hexdigest()[:24]
    return lock_directory(database_path) / f"{digest}.lock"


@contextmanager
def project_index_lock(database_path: str | Path, root: str | Path) -> Iterator[None]:
    """Serialize indexing of one project across threads and processes."""
    path = project_lock_path(database_path, root)
    handle = path.open("a+b")
    try:
        if os.name == "nt":  # pragma: no cover - exercised on Windows
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":  # pragma: no cover - exercised on Windows
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
