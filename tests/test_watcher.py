from __future__ import annotations

from pathlib import Path
from threading import Event

import pytest

from agent_memory.watcher import refresh_if_changed, watch_project


def test_watcher_rejects_invalid_intervals_and_missing_roots(database, project_root: Path):
    with pytest.raises(ValueError, match="at least 0.2"):
        watch_project(database, project_root, interval=0.1)
    with pytest.raises(NotADirectoryError):
        watch_project(database, project_root / "missing", interval=0.2)


def test_refresh_if_changed_returns_none_when_metadata_is_unchanged(
    database, project_root: Path
):
    snapshot, first = refresh_if_changed(database, project_root)
    assert first is not None
    second_snapshot, second = refresh_if_changed(database, project_root, snapshot)
    assert second is None
    assert second_snapshot == snapshot


def test_watcher_survives_transient_errors(
    database, project_root: Path, monkeypatch: pytest.MonkeyPatch
):
    from agent_memory import watcher

    calls = 0
    errors: list[Exception] = []
    stop = Event()

    def flaky_refresh(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary filesystem failure")
        return {}, {"project": "project", "indexed": 1}

    monkeypatch.setattr(watcher, "refresh_if_changed", flaky_refresh)

    def on_index(_result):
        stop.set()

    watch_project(
        database,
        project_root,
        interval=0.2,
        stop_event=stop,
        on_index=on_index,
        on_error=errors.append,
    )

    assert calls == 2
    assert len(errors) == 1
    assert "temporary" in str(errors[0])


def test_watcher_raises_when_no_error_handler_is_configured(
    database, project_root: Path, monkeypatch: pytest.MonkeyPatch
):
    from agent_memory import watcher

    def failing_refresh(*_args, **_kwargs):
        raise RuntimeError("fatal")

    monkeypatch.setattr(watcher, "refresh_if_changed", failing_refresh)

    with pytest.raises(RuntimeError, match="fatal"):
        watch_project(database, project_root, interval=0.2)


def test_refresh_reindexes_changed_files(database, project_root: Path):
    snapshot, first = refresh_if_changed(database, project_root)
    assert first is not None

    target = project_root / "src" / "main.py"
    target.write_text("class ChangedApp:\n    pass\n", encoding="utf-8")
    changed, result = refresh_if_changed(database, project_root, snapshot)

    assert result is not None
    assert changed != snapshot
    assert result["indexed"] >= 1


def test_refresh_uses_optional_in_process_lock(database, project_root: Path):
    from threading import Lock

    snapshot, result = refresh_if_changed(
        database, project_root, index_lock=Lock()
    )
    assert result is not None
    assert snapshot
