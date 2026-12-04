"""Resolve which project a memory request belongs to.

A server launched for one checkout can use that checkout directly. A shared
server (the common global MCP installation) cannot: the agent may use it from
any workspace. In that case the server asks the MCP client for its workspace
roots, which is the only client-agnostic way to know the active project.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from .config import env_project_root, is_shared_workspace, is_unsafe_project_root
from .database import Database

# A directory containing one of these is treated as a project checkout when the
# MCP client does not implement workspace roots. The marker list covers the
# common ecosystems without pretending to understand every build system.
PROJECT_MARKERS = (
    ".git",
    ".hg",
    "pyproject.toml",
    "setup.py",
    "package.json",
    "pnpm-workspace.yaml",
    "pubspec.yaml",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "composer.json",
    "Gemfile",
    "mix.exs",
)

_ROOTS_CACHE_SECONDS = 5.0


@dataclass(frozen=True)
class ResolvedProject:
    """A registered project plus how it was selected."""

    root: Path
    project: dict
    source: str
    shared_workspace: bool = False

    def as_dict(self, *, include_project: bool = True) -> dict:
        value = {
            "project_root": str(self.root),
            "project_source": self.source,
            "shared_workspace": self.shared_workspace,
        }
        if include_project:
            value["project"] = self.project["name"]
            value["project_id"] = self.project["id"]
        return value


def path_from_root_uri(uri: str) -> Path | None:
    """Convert an MCP ``file://`` root URI to a local path."""
    uri = str(uri)
    parsed = urlparse(uri)
    if parsed.scheme not in ("", "file"):
        return None
    if parsed.scheme == "file":
        raw = url2pathname(unquote(parsed.path))
        if parsed.netloc and parsed.netloc not in ("", "localhost"):
            raw = f"//{parsed.netloc}{raw}"
    else:
        raw = uri
    return Path(raw).expanduser()


class ProjectResolver:
    """Choose a project root for each tool call and register it on demand."""

    def __init__(self, database: Database, configured_root: str | Path):
        self._database = database
        self.configured_root = Path(configured_root).expanduser().resolve()
        self._selected: Path | None = None
        self._selected_source: str | None = None
        self._roots_supported: bool | None = None
        self._roots_cache: tuple[Path, ...] = ()
        self._roots_cached_at = 0.0
        initial = env_project_root()
        if initial is not None:
            self._selected = initial
            self._selected_source = "environment"

    @property
    def selected_root(self) -> Path | None:
        return self._selected

    def select(self, root: str | Path) -> ResolvedProject:
        """Pin subsequent calls to an explicit project root.

        Registration happens first so an invalid path never leaves the session
        pinned to a project that does not exist.
        """
        path = Path(root).expanduser().resolve()
        project = self._register(path, source="explicit")
        self._selected = path
        self._selected_source = "explicit"
        self._roots_cache = ()
        self._roots_cached_at = 0.0
        return project

    async def resolve(
        self,
        project_root: str | Path | None = None,
        ctx: Any | None = None,
    ) -> ResolvedProject:
        if project_root is not None:
            return self.select(project_root)

        # An explicit selection (memory_use_project or an environment variable)
        # is sticky. Otherwise prefer the client's current workspace roots so a
        # single global server follows the project the developer has open.
        if self._selected is not None:
            return self._register(self._selected, source=self._selected_source or "selected")

        roots = await self._client_roots(ctx)
        chosen = self._choose(roots)
        if chosen is not None:
            return self._register(chosen, source="client-root")

        # A server configured for one checkout is authoritative when the client
        # cannot report workspace roots. The process directory is only a
        # fallback for the shared installer workspace.
        if not is_shared_workspace(self.configured_root):
            return self._register(self.configured_root, source="configured")

        # A global server is often launched from the workspace directory by the
        # client even when roots/list is unsupported. Only trust the process
        # directory when it contains a recognizable project marker.
        detected = detect_process_project()
        if detected is not None:
            return self._register(detected, source="process-cwd")

        return self._register(self.configured_root, source="configured")

    async def _client_roots(self, ctx: Any | None) -> tuple[Path, ...]:
        if ctx is None or self._roots_supported is False:
            return ()
        now = time.monotonic()
        if self._roots_cache and now - self._roots_cached_at < _ROOTS_CACHE_SECONDS:
            return self._roots_cache
        try:
            result = await ctx.session.list_roots()
        except Exception:
            # Most clients either do not advertise the roots capability or do
            # not implement it. Cache the failure so every tool call is not
            # slowed down by a request that can never succeed.
            self._roots_supported = False
            return ()
        self._roots_supported = True
        roots = getattr(result, "roots", None) or ()
        paths: list[Path] = []
        for item in roots:
            path = path_from_root_uri(getattr(item, "uri", ""))
            if path is not None and path.is_dir():
                paths.append(path)
        self._roots_cache = tuple(paths)
        self._roots_cached_at = now
        return self._roots_cache

    def _choose(self, roots: tuple[Path, ...]) -> Path | None:
        if not roots:
            return None
        usable = [root for root in roots if not is_unsafe_project_root(root)]
        if not usable:
            return None
        cwd = Path.cwd().resolve()
        for root in usable:
            if cwd == root or cwd.is_relative_to(root):
                return root
        for root in usable:
            if self.configured_root == root or self.configured_root.is_relative_to(root):
                return root
        # Multiple unrelated workspaces are rare. Prefer the first declared
        # root; the agent can call memory_use_project to pin another one.
        return usable[0]

    def _register(self, root: Path, *, source: str) -> ResolvedProject:
        project = self._database.register_project(root)
        return ResolvedProject(
            root=Path(project["root"]),
            project=project,
            source=source,
            shared_workspace=is_shared_workspace(root),
        )


def detect_process_project(start: str | Path | None = None) -> Path | None:
    """Find the nearest project checkout at or above a starting directory.

    Used only as a fallback when neither an explicit root nor MCP workspace
    roots are available. Walking stops before the home directory or filesystem
    root so a server launched in ``$HOME`` never indexes an entire user tree.
    """
    try:
        path = Path(start or Path.cwd()).expanduser().resolve()
    except OSError:
        return None
    home = Path.home().resolve()
    for candidate in (path, *path.parents):
        if candidate == home or candidate == Path(candidate.anchor):
            return None
        if any((candidate / marker).exists() for marker in PROJECT_MARKERS):
            return candidate
    return None
