"""Polling-based local file watcher with no native runtime dependency."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from threading import Event, Lock

from .config import DEFAULT_MAX_FILE_BYTES
from .database import Database
from .indexer import _iter_project_files, index_project

logger = logging.getLogger(__name__)


def project_snapshot(
    root: str | Path, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
) -> dict[str, tuple[int, int, int]]:
    """Return a cheap metadata snapshot keyed by project-relative file path."""
    project_root = Path(root).expanduser().resolve()
    snapshot = {}
    for _path, relative, _language, stat in _iter_project_files(project_root, max_file_bytes):
        snapshot[relative] = (stat.st_mtime_ns, stat.st_size, getattr(stat, "st_ino", 0))
    return snapshot


def refresh_if_changed(
    database: Database,
    root: str | Path,
    previous: dict[str, tuple[int, int, int]] | None = None,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    index_lock: Lock | None = None,
) -> tuple[dict[str, tuple[int, int, int]], dict | None]:
    """Refresh the index when the project file metadata snapshot has changed."""
    current = project_snapshot(root, max_file_bytes)
    if previous is not None and current == previous:
        return current, None
    if index_lock is None:
        result = index_project(
            database, root, max_file_bytes=max_file_bytes, trigger="watcher"
        )
    else:
        with index_lock:
            result = index_project(
                database, root, max_file_bytes=max_file_bytes, trigger="watcher"
            )
    return current, result.as_dict()


def watch_project(
    database: Database,
    root: str | Path,
    *,
    interval: float = 1.0,
    stop_event: Event | None = None,
    on_index: Callable[[dict], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    index_lock: Lock | None = None,
) -> None:
    """Keep a project index fresh until stop_event is set.

    A transient filesystem or database error must not kill the watcher: without
    the loop the agent would silently retrieve a stale index for the rest of the
    session. Errors are reported and the loop retries on the next interval.
    """
    if interval < 0.2:
        raise ValueError("Watch interval must be at least 0.2 seconds.")
    project_root = Path(root).expanduser().resolve()
    if not project_root.is_dir():
        raise NotADirectoryError(f"Project directory does not exist: {project_root}")
    stop = stop_event or Event()
    snapshot: dict[str, tuple[int, int, int]] | None = None
    while not stop.is_set():
        try:
            snapshot, result = refresh_if_changed(
                database,
                project_root,
                snapshot,
                max_file_bytes=max_file_bytes,
                index_lock=index_lock,
            )
            if result is not None and on_index:
                on_index(result)
        except Exception as exc:  # noqa: BLE001 - watcher must survive failures
            if on_error is None:
                raise
            on_error(exc)
        stop.wait(interval)
    logger.debug("Watcher stopped for %s", project_root)
