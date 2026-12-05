"""Incremental filesystem indexer with lightweight symbol and import extraction."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from pathspec import GitIgnoreSpec

from .config import (
    DEFAULT_CHUNK_LINES,
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_MAX_FILES,
    IGNORED_DIRECTORIES,
    IGNORED_FILE_NAMES,
    IGNORED_SUFFIXES,
)
from .database import Database
from .locks import project_index_lock
from .structure import save_structure

_IGNORED_DIRECTORY_NAMES = {name.casefold() for name in IGNORED_DIRECTORIES}

SPECIAL_FILE_LANGUAGES = {
    "dockerfile": "dockerfile", "makefile": "makefile", "justfile": "makefile",
    "procfile": "text", "gemfile": "ruby", "rakefile": "ruby",
    ".gitignore": "gitignore", ".dockerignore": "gitignore",
}

LANGUAGES = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".jsx": "javascript",
    ".mjs": "javascript", ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".dart": "dart", ".java": "java", ".kt": "kotlin", ".kts": "kotlin",
    ".go": "go", ".rs": "rust", ".rb": "ruby", ".php": "php", ".swift": "swift",
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp",
    ".cs": "csharp", ".md": "markdown", ".mdx": "markdown", ".rst": "text",
    ".txt": "text", ".toml": "toml", ".yaml": "yaml", ".yml": "yaml",
    ".json": "json", ".xml": "xml", ".sql": "sql", ".sh": "shell", ".bash": "shell",
    ".html": "html", ".css": "css", ".scss": "scss", ".vue": "vue", ".svelte": "svelte",
    ".gradle": "gradle", ".properties": "properties", ".env.example": "dotenv-example",
}

_SYMBOL_PATTERNS = [
    ("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)", re.M)),
    ("function", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+\*?([A-Za-z_$][\w$]*)\s*\(", re.M)),
    ("function", re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^\n]*\)|[A-Za-z_$][\w$]*)\s*=>", re.M)),
    ("function", re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(", re.M)),
    ("function", re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*[<(]", re.M)),
    ("function", re.compile(r"^\s*(?:static\s+)?(?:Future<[^>]+>|[\w<>?\[\].]+)\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*(?:\{|=>)", re.M)),
]
_IMPORT_PATTERNS = [
    re.compile(r"^\s*from\s+([\w.]+)\s+import\s+", re.M),
    re.compile(r"^\s*import\s+(?:[\w{}*,\s]+\s+from\s+)?['\"]([^'\"]+)['\"]", re.M),
    re.compile(r"^\s*import\s+['\"]([^'\"]+)['\"]", re.M),
    re.compile(r"^\s*(?:const|let|var)\s+.*?require\(['\"]([^'\"]+)['\"]\)", re.M),
    re.compile(r"^\s*import\s+([\w./]+)", re.M),
]


@dataclass
class IndexResult:
    project: str
    project_root: str = ""
    scanned: int = 0
    indexed: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    skipped: int = 0
    symbols: int = 0
    truncated: bool = False
    duration_seconds: float = 0.0

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _chunks(
    text: str,
    size: int = DEFAULT_CHUNK_LINES,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
):
    if size <= 0:
        raise ValueError("Chunk size must be positive.")
    if overlap < 0 or overlap >= size:
        raise ValueError("Chunk overlap must be non-negative and smaller than size.")
    lines = text.splitlines()
    if not lines:
        return [(1, 1, "")]
    start = 0
    while start < len(lines):
        end = min(len(lines), start + size)
        yield start + 1, end, "\n".join(lines[start:end])
        if end == len(lines):
            break
        start = end - overlap


def _python_symbols(text: str) -> list[dict]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    found: list[dict] = []
    lines = text.splitlines()

    def visit(nodes, prefix: str = "") -> None:
        for node in nodes:
            if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                qualified = f"{prefix}.{node.name}" if prefix else node.name
                signature = (
                    lines[node.lineno - 1].strip()
                    if node.lineno <= len(lines)
                    else node.name
                )
                found.append({
                    "name": node.name, "qualified_name": qualified, "kind": kind,
                    "start_line": node.lineno, "end_line": getattr(node, "end_lineno", node.lineno),
                    "signature": signature[:500],
                })
                if isinstance(node, ast.ClassDef):
                    visit(node.body, qualified)
    visit(tree.body)
    return found


def _extract_symbols(text: str, language: str) -> list[dict]:
    if language == "python":
        return _python_symbols(text)
    lines = text.splitlines()
    found: dict[tuple[str, int], dict] = {}
    for kind, pattern in _SYMBOL_PATTERNS:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            name = match.group(1)
            signature = lines[line - 1].strip() if line <= len(lines) else name
            found[(name, line)] = {
                "name": name, "qualified_name": name, "kind": kind,
                "start_line": line, "end_line": line, "signature": signature[:500],
            }
    return sorted(found.values(), key=lambda item: (item["start_line"], item["name"]))


def _extract_imports(text: str, language: str) -> list[tuple[str, int]]:
    if language == "python":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree:
            result = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    result.extend((alias.name, node.lineno) for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    module = "." * node.level + (node.module or "")
                    if module:
                        result.append((module, node.lineno))
            return result
    result = []
    for pattern in _IMPORT_PATTERNS:
        result.extend(
            (match.group(1), text.count("\n", 0, match.start()) + 1)
            for match in pattern.finditer(text)
        )
    return list(dict.fromkeys(result))


def _ignored(relative: str, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
    parts = Path(relative).parts
    if any(part.casefold() in _IGNORED_DIRECTORY_NAMES for part in parts[:-1]):
        return True
    name = Path(relative).name.lower()
    if name in IGNORED_FILE_NAMES or Path(name).suffix.lower() in IGNORED_SUFFIXES:
        return True
    if name.startswith(".env") and name not in {".env.example", ".env.sample", ".env.template"}:
        return True
    # Git applies ignore files from the root down; a deeper file can re-include
    # a path that a parent ignored with ``!pattern``.  Track the last matching
    # rule instead of treating any parent match as final.
    ignored = False
    for base, spec in specs:
        local_path = relative if not base else Path(relative).relative_to(base).as_posix()
        result = spec.check_file(local_path)
        if result.include is not None:
            ignored = bool(result.include)
    return ignored


def _ignored_directory(relative: str, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
    """Check a directory before descending into it.

    Pruning ignored directories early is a major performance win on projects
    with large generated trees; matching files after walking them is too late.
    """
    if Path(relative).name.casefold() in _IGNORED_DIRECTORY_NAMES:
        return True
    ignored = False
    for base, spec in specs:
        local_path = relative if not base else Path(relative).relative_to(base).as_posix()
        for candidate in (local_path, f"{local_path}/"):
            result = spec.check_file(candidate)
            if result.include is not None:
                ignored = bool(result.include)
    return ignored


def _iter_project_files(root: Path, max_file_bytes: int):
    ignore_specs: dict[str, GitIgnoreSpec] = {}
    exclude_spec: GitIgnoreSpec | None = None
    exclude_file = root / ".git" / "info" / "exclude"
    if exclude_file.is_file():
        try:
            exclude_spec = GitIgnoreSpec.from_lines(
                exclude_file.read_text(encoding="utf-8").splitlines()
            )
        except (OSError, UnicodeError):
            pass
    for current, dirs, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        base = "" if current_path == root else current_path.relative_to(root).as_posix()
        ignore_file = current_path / ".gitignore"
        if ignore_file.is_file():
            try:
                ignore_specs[base] = GitIgnoreSpec.from_lines(
                    ignore_file.read_text(encoding="utf-8").splitlines()
                )
            except (OSError, UnicodeError):
                pass
        specs = [
            (ignore_base, spec)
            for ignore_base, spec in sorted(ignore_specs.items(), key=lambda item: len(item[0]))
            if not ignore_base or base == ignore_base or base.startswith(ignore_base + "/")
        ]
        if exclude_spec is not None:
            specs.insert(0, ("", exclude_spec))
        dirs[:] = [
            d for d in dirs
            if not (current_path / d).is_symlink()
            and not _ignored_directory(
                f"{base}/{d}" if base else d,
                specs,
            )
        ]
        for filename in filenames:
            file_path = current_path / filename
            if file_path.is_symlink():
                continue
            try:
                relative = file_path.relative_to(root).as_posix()
                if _ignored(relative, specs):
                    continue
                language = (
                    "dotenv-example"
                    if filename.lower() in {".env.example", ".env.sample", ".env.template"}
                    else SPECIAL_FILE_LANGUAGES.get(filename.lower())
                    or LANGUAGES.get(file_path.suffix.lower())
                )
                if not language:
                    continue
                stat = file_path.stat()
                if stat.st_size > max_file_bytes:
                    continue
                yield file_path, relative, language, stat
            except OSError:
                continue


def _resolve_import(import_path: str, source_path: str, file_lookup: dict[str, int]) -> str | None:
    raw = import_path.strip().strip("\"'")
    if not raw:
        return None
    candidates: list[str] = []
    if raw.startswith("."):
        # Python relative imports: one dot is the current package; each extra
        # dot walks one package up. JavaScript relative imports also start with
        # a dot, so treat a bare "." or ".." the same way.
        level = len(raw) - len(raw.lstrip("."))
        rest = raw[level:]
        base = Path(source_path).parent
        for _ in range(max(0, level - 1)):
            base = base.parent
        candidates.append((base / rest).as_posix() if rest else base.as_posix())
    else:
        candidates.append(raw)
        if "." in raw:
            candidates.append(raw.replace(".", "/"))
    expanded: list[str] = []
    for candidate in candidates:
        candidate = candidate.removeprefix("./").rstrip("/")
        expanded.append(candidate)
        for ext in LANGUAGES:
            expanded.extend([
                candidate + ext,
                candidate + "/index" + ext,
                candidate + "/__init__" + ext,
            ])
    for candidate in expanded:
        if candidate in file_lookup:
            return candidate
    suffixes = [candidate for candidate in expanded if "/" in candidate]
    for suffix in suffixes:
        matches = [path for path in file_lookup if path.endswith("/" + suffix) or path == suffix]
        if len(matches) == 1:
            return matches[0]
    return None


def index_project(
    database: Database,
    root: str | Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
    trigger: str = "manual",
    record_history: bool = True,
) -> IndexResult:
    """Index a project while holding the shared cross-process project lock."""
    with project_index_lock(database.path, root):
        return _index_project(
            database,
            root,
            max_file_bytes=max_file_bytes,
            max_files=max_files,
            trigger=trigger,
            record_history=record_history,
        )


def _index_project(
    database: Database,
    root: str | Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
    trigger: str = "manual",
    record_history: bool = True,
) -> IndexResult:
    started = time.perf_counter()
    project_root = Path(root).expanduser().resolve()
    project = database.get_project(project_root) or database.register_project(project_root)
    result = IndexResult(
        project=project["name"],
        project_root=project["root"],
    )
    with database.connect() as connection:
        known = {
            row["path"]: dict(row)
            for row in connection.execute(
                """SELECT id, path, sha256, size, mtime_ns, line_count
                   FROM files WHERE project_id=?""",
                (project["id"],),
            )
        }
        seen: set[str] = set()
        for file_path, relative, language, stat in _iter_project_files(project_root, max_file_bytes):
            if result.scanned >= max_files:
                result.truncated = True
                break
            result.scanned += 1
            seen.add(relative)
            previous = known.get(relative)
            if (
                previous
                and previous["size"] == stat.st_size
                and previous["mtime_ns"] == stat.st_mtime_ns
                # A migrated database has line_count=0 for old rows. Read each
                # non-empty file once to backfill it instead of reporting zero
                # lines forever.
                and (previous["line_count"] > 0 or stat.st_size == 0)
            ):
                # The watcher already uses this cheap metadata check. Reusing it
                # here keeps task-start retrieval fast on large repositories.
                result.unchanged += 1
                continue
            try:
                raw = file_path.read_bytes()
                if b"\x00" in raw:
                    result.skipped += 1
                    continue
                text = raw.decode("utf-8")
            except (OSError, UnicodeError):
                result.skipped += 1
                continue
            digest = hashlib.sha256(raw).hexdigest()
            line_count = len(text.splitlines())
            if previous and previous["sha256"] == digest:
                # Metadata changed but content did not. Refresh the stored
                # metadata so the next scan can take the fast path.
                connection.execute(
                    """UPDATE files
                       SET language=?, size=?, mtime_ns=?, line_count=?,
                           indexed_at=CURRENT_TIMESTAMP
                       WHERE id=?""",
                    (
                        language,
                        stat.st_size,
                        stat.st_mtime_ns,
                        line_count,
                        previous["id"],
                    ),
                )
                result.unchanged += 1
                continue
            if previous:
                file_id = previous["id"]
                old_chunk_ids = [
                    row[0] for row in connection.execute(
                        "SELECT id FROM chunks WHERE file_id=?", (file_id,)
                    )
                ]
                old_symbol_ids = [
                    row[0] for row in connection.execute(
                        "SELECT id FROM symbols WHERE file_id=?", (file_id,)
                    )
                ]
                connection.executemany(
                    "DELETE FROM chunk_fts WHERE rowid=?", [(item,) for item in old_chunk_ids]
                )
                connection.executemany(
                    "DELETE FROM symbol_fts WHERE rowid=?", [(item,) for item in old_symbol_ids]
                )
                connection.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))
                connection.execute("DELETE FROM symbols WHERE file_id=?", (file_id,))
                connection.execute("DELETE FROM imports WHERE file_id=?", (file_id,))
                connection.execute(
                    "DELETE FROM relations WHERE source_file_id=? OR target_file_id=?",
                    (file_id, file_id),
                )
                connection.execute(
                    """UPDATE files SET language=?, sha256=?, size=?, mtime_ns=?,
                       line_count=?, indexed_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (
                        language,
                        digest,
                        stat.st_size,
                        stat.st_mtime_ns,
                        line_count,
                        file_id,
                    ),
                )
                result.updated += 1
            else:
                cursor = connection.execute(
                    """INSERT INTO files(
                           project_id,path,language,sha256,size,mtime_ns,line_count)
                       VALUES(?,?,?,?,?,?,?)""",
                    (
                        project["id"],
                        relative,
                        language,
                        digest,
                        stat.st_size,
                        stat.st_mtime_ns,
                        line_count,
                    ),
                )
                file_id = cursor.lastrowid
                result.added += 1
            for start_line, end_line, content in _chunks(text):
                cursor = connection.execute(
                    "INSERT INTO chunks(file_id,start_line,end_line,content) VALUES(?,?,?,?)",
                    (file_id, start_line, end_line, content),
                )
                chunk_id = cursor.lastrowid
                connection.execute(
                    "INSERT INTO chunk_fts(rowid,path,content) VALUES(?,?,?)",
                    (chunk_id, relative, content),
                )
            symbols = _extract_symbols(text, language)
            for symbol in symbols:
                cursor = connection.execute(
                    """INSERT INTO symbols(file_id,name,qualified_name,kind,start_line,end_line,signature)
                       VALUES(?,?,?,?,?,?,?)""",
                    (file_id, symbol["name"], symbol["qualified_name"], symbol["kind"],
                     symbol["start_line"], symbol["end_line"], symbol["signature"]),
                )
                symbol_id = cursor.lastrowid
                connection.execute(
                    "INSERT INTO symbol_fts(rowid,name,qualified_name,signature) VALUES(?,?,?,?)",
                    (symbol_id, symbol["name"], symbol["qualified_name"], symbol["signature"]),
                )
            for import_path, line in _extract_imports(text, language):
                connection.execute(
                    "INSERT INTO imports(file_id,import_path,line) VALUES(?,?,?)",
                    (file_id, import_path, line),
                )
            result.indexed += 1
            result.symbols += len(symbols)

        # When the file limit stops the scan, the unseen files are not proven
        # deleted. Skipping deletion avoids wiping a large project's index.
        if not result.truncated:
            deleted_paths = set(known) - seen
            for relative in deleted_paths:
                file_id = known[relative]["id"]
                chunk_ids = [
                    row[0] for row in connection.execute(
                        "SELECT id FROM chunks WHERE file_id=?", (file_id,)
                    )
                ]
                symbol_ids = [
                    row[0] for row in connection.execute(
                        "SELECT id FROM symbols WHERE file_id=?", (file_id,)
                    )
                ]
                connection.executemany(
                    "DELETE FROM chunk_fts WHERE rowid=?", [(item,) for item in chunk_ids]
                )
                connection.executemany(
                    "DELETE FROM symbol_fts WHERE rowid=?", [(item,) for item in symbol_ids]
                )
                connection.execute("DELETE FROM files WHERE id=?", (file_id,))
                result.deleted += 1

        connection.execute("DELETE FROM relations WHERE project_id=?", (project["id"],))
        file_lookup = {
            row["path"]: row["id"]
            for row in connection.execute(
                "SELECT id,path FROM files WHERE project_id=?", (project["id"],)
            )
        }
        for row in connection.execute(
            """SELECT i.file_id, i.import_path, i.line, f.path
               FROM imports i JOIN files f ON f.id=i.file_id WHERE f.project_id=?""",
            (project["id"],),
        ):
            target_path = _resolve_import(row["import_path"], row["path"], file_lookup)
            if target_path and file_lookup[target_path] != row["file_id"]:
                connection.execute(
                    """INSERT OR IGNORE INTO relations(project_id,source_file_id,target_file_id,kind,source_line)
                       VALUES(?,?,?,?,?)""",
                    (project["id"], row["file_id"], file_lookup[target_path], "imports", row["line"]),
                )
        connection.execute(
            "UPDATE projects SET indexed_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (project["id"],),
        )
    result.duration_seconds = round(time.perf_counter() - started, 4)
    if record_history:
        database.record_run(project["id"], result.as_dict(), trigger=trigger)
        changed = bool(result.indexed or result.deleted)
        if changed or trigger in {"manual", "cli", "mcp"}:
            summary = (
                f"Indexed {result.indexed} files "
                f"(+{result.added} ~{result.updated} -{result.deleted}), "
                f"{result.symbols} symbols in {result.duration_seconds:.2f}s"
            )
            database.record_event(
                project["id"],
                "index.completed",
                summary,
                detail={
                    "trigger": trigger,
                    **{
                        key: value
                        for key, value in result.as_dict().items()
                        if key not in {"project", "project_root"}
                    },
                },
            )
        if not result.truncated:
            save_structure(database, project["id"])
    return result
