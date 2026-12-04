from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent_memory.database import Database


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    root = tmp_path / "sample-project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text(
        "from src.service import run\n\nclass App:\n    pass\n",
        encoding="utf-8",
    )
    (root / "src" / "service.py").write_text(
        "def run():\n    return 'ok'\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def other_project(tmp_path: Path) -> Path:
    root = tmp_path / "other-project"
    root.mkdir()
    (root / "main.py").write_text("class OtherApp:\n    pass\n", encoding="utf-8")
    return root


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return Database(tmp_path / "memory.sqlite3")


@pytest.fixture
def posix_only() -> None:
    if os.name == "nt":
        pytest.skip("POSIX file modes are not available on Windows")
