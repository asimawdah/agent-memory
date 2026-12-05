"""Reproducible token-size comparison for Amom retrieval formats.

Run from the repository root:

    python benchmarks/token_efficiency.py

The benchmark builds a synthetic project, indexes it, and compares four shapes
of the same data: JSON, the previous compact renderer, the current minimal
compact renderer, and locations-only. It uses characters as the stable metric
and reports a four-characters-per-token estimate, matching the budget model
used by the library.

The current MCP defaults also request fewer results (2 for search, 3 for task
context), so real default responses are smaller than the "minimal" row here,
which renders the same six-result payload as the other rows.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from amom.database import Database
from amom.indexer import index_project
from amom.render import render_context, render_search
from amom.retrieval import get_context, remember, search_code, search_memories

LEGACY_RENDER = {
    "max_chars": 2600,
    "max_files": 6,
    "snippet_files": 6,
    "max_symbols": 6,
    "max_memories": 6,
    "max_dependencies": 6,
    "max_events": 4,
    "max_lines": 6,
    "snippet_chars": 320,
    "memory_chars": 260,
}


def build_project(root: Path) -> None:
    (root / "src").mkdir(parents=True)
    (root / "README.md").write_text("# Token benchmark\n", encoding="utf-8")
    (root / "src" / "shared.py").write_text(
        "\n".join(
            [
                "def normalize_token(value: str) -> str:",
                '    """Normalize a token for comparison."""',
                "    return value.strip().casefold()",
                "",
                "def validate_token(value: str) -> bool:",
                '    """Validate a token before use."""',
                "    return bool(normalize_token(value))",
                "",
            ]
        ),
        encoding="utf-8",
    )
    for index in range(8):
        body = [
            "from src.shared import normalize_token, validate_token",
            "",
            f"class Service{index}:",
            f'    """Service {index} handles token validation and search."""',
            "",
            "    def handle(self, token: str) -> str:",
            "        if not validate_token(token):",
            '            raise ValueError("invalid token")',
            "        return normalize_token(token)",
            "",
            "    def search(self, query: str) -> list[str]:",
            "        return [query.strip().casefold()]",
            "",
        ]
        body.extend(
            f"    # context line {line} for token validation service {index}"
            for line in range(40)
        )
        (root / "src" / f"service_{index}.py").write_text(
            "\n".join(body) + "\n", encoding="utf-8"
        )


def measure(
    label: str,
    json_payload: object,
    legacy: str,
    minimal: str,
    locations: str,
    *,
    legacy_label: str,
) -> None:
    json_text = json.dumps(json_payload, ensure_ascii=False, indent=2)
    sizes = {
        "json": len(json_text),
        legacy_label: len(legacy),
        "minimal": len(minimal),
        "locations": len(locations),
    }
    print(f"\n{label}")
    for name, size in sizes.items():
        print(f"  {name:16} {size:6} chars  ~{(size + 3) // 4:5} tokens")
    for name in (legacy_label, "minimal", "locations"):
        reduction = 100 * (1 - sizes[name] / sizes["json"])
        print(f"  {name:16} {reduction:5.1f}% smaller than JSON")
    further = 100 * (1 - sizes["minimal"] / sizes[legacy_label])
    print(f"  minimal is {further:.1f}% smaller than {legacy_label}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="amom-bench-") as directory:
        root = Path(directory) / "project"
        build_project(root)
        database = Database(Path(directory) / "memory.sqlite3")
        database.register_project(root)
        index_project(database, root)
        remember(
            database,
            "Token validation happens in the shared middleware before handlers run.",
            root=root,
            category="architecture",
        )
        remember(
            database,
            "Never log raw token values; log only the token identifier.",
            root=root,
            category="pitfall",
        )
        remember(
            database,
            "Token refresh work is still in progress.",
            root=root,
            category="progress",
        )

        query = "token validation service"
        code = search_code(database, root, query, limit=6)
        memories = search_memories(database, query, root, limit=5, max_chars=260)
        search_payload = {**code, "memories": memories}
        legacy_search = {
            key: value
            for key, value in LEGACY_RENDER.items()
            if key not in {"max_dependencies", "max_events"}
        }
        measure(
            "memory_search",
            search_payload,
            render_search(search_payload, **legacy_search),
            render_search(search_payload),
            render_search(search_payload, detail="locations"),
            legacy_label="v0.3 compact",
        )

        context = get_context(database, root, query, max_tokens=1500, limit=6)
        measure(
            "memory_begin_task",
            context,
            render_context(context, **LEGACY_RENDER),
            render_context(context, max_chars=1500 * 4),
            render_context(context, detail="locations", max_chars=1500 * 4),
            legacy_label="v0.3 compact",
        )


if __name__ == "__main__":
    main()
