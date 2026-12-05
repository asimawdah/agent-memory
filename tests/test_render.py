from __future__ import annotations

import json

import pytest

from amom.render import (
    normalize_format,
    render_context,
    render_recall,
    render_search,
)


def _payload() -> dict:
    long_snippet = "\n".join(
        [
            "class AuthService:",
            "    def login(self, name: str) -> str:",
            "        token = create_token(name)",
            "        return token",
            *[f"    # padding line {index}" for index in range(20)],
        ]
    )
    return {
        "project": "demo",
        "project_root": "/tmp/demo",
        "project_id": 1,
        "files": [
            {
                "path": "src/auth.py",
                "language": "python",
                "start_line": 10,
                "end_line": 34,
                "snippet": long_snippet,
                "score": 9.75,
            },
            {
                "path": "tests/test_auth.py",
                "language": "python",
                "start_line": 3,
                "end_line": 12,
                "snippet": "def test_login():\n    assert login('x')\n",
                "score": 4.5,
            },
        ],
        "symbols": [
            {
                "name": "AuthService",
                "qualified_name": "AuthService",
                "kind": "class",
                "path": "src/auth.py",
                "start_line": 10,
                "end_line": 34,
                "signature": "class AuthService:",
                "score": 8.0,
            },
            {
                "name": "login",
                "qualified_name": "AuthService.login",
                "kind": "method",
                "path": "src/auth.py",
                "start_line": 11,
                "end_line": 14,
                "signature": "def login(self, name: str) -> str:",
                "score": 7.0,
            },
            {
                "name": "create_token",
                "qualified_name": "create_token",
                "kind": "function",
                "path": "src/tokens.py",
                "start_line": 4,
                "end_line": 8,
                "signature": "def create_token(name: str) -> str:",
                "score": 3.0,
            },
        ],
        "memories": [
            {
                "id": 7,
                "category": "decision",
                "content": "Use short-lived access tokens and refresh them explicitly.",
                "updated_at": "2026-12-01 10:00:00",
                "source": "mcp-agent",
                "importance": 0.9,
                "tags": ["auth"],
                "score": 5.5,
            }
        ],
    }


def test_compact_search_is_much_smaller_and_keeps_the_evidence():
    payload = _payload()
    compact = render_search(payload)
    json_text = json.dumps(payload, ensure_ascii=False)

    assert len(compact) < len(json_text) * 0.55
    assert "src/auth.py:10-" in compact
    assert "class AuthService:" in compact
    assert "S create_token function src/tokens.py:4" in compact
    assert "M #7 decision 2026-12-01" in compact
    assert "short-lived access tokens" in compact
    assert '"score"' not in compact
    assert '"language"' not in compact
    # Only the first file pays for a snippet; the next hit is a cheap location.
    assert "F tests/test_auth.py:3-12" in compact
    assert "def test_login" not in compact
    # Symbols already covered by a file range are not repeated.
    assert "S AuthService" not in compact
    assert "S AuthService.login" not in compact


def test_context_caps_dependencies_and_events_by_default():
    payload = {
        **_payload(),
        "dependencies": [
            {"source": f"src/a{index}.py", "target": "src/shared.py", "source_line": index}
            for index in range(5)
        ],
        "recent_events": [
            {
                "kind": "index.completed",
                "summary": f"Indexed batch {index}",
                "created_at": "2026-12-01 10:00:00",
            }
            for index in range(5)
        ],
    }
    text = render_context(payload)
    assert text.count("\nD ") == 2
    assert text.count("\nE ") == 1
    assert "Indexed batch 2" not in text


def test_locations_format_drops_snippets_and_is_the_cheapest():
    payload = _payload()
    compact = render_search(payload)
    locations = render_search(payload, detail="locations")

    assert len(locations) < len(compact)
    assert "F src/auth.py:10-34" in locations
    assert "class AuthService:" not in locations
    assert "def test_login" not in locations
    assert "M #7 decision:" in locations


def test_renderer_enforces_a_hard_character_budget():
    payload = {
        "project": "large",
        "files": [
            {
                "path": f"src/module_{index}.py",
                "start_line": 1,
                "end_line": 30,
                "snippet": "\n".join(f"line {line}" for line in range(30)),
            }
            for index in range(50)
        ],
        "symbols": [],
        "memories": [],
    }
    text = render_search(payload, max_chars=600, max_files=50)
    assert len(text) <= 600
    assert text.endswith("…")


def test_context_renders_structure_query_dependencies_and_events():
    payload = {
        **_payload(),
        "query": "auth login",
        "structure": {
            "file_count": 12,
            "total_lines": 1200,
            "languages": {"python": {"files": 10, "lines": 1100}},
            "directories": {"src": {"files": 8, "symbols": 20}},
            "entry_points": ["README.md", "pyproject.toml"],
        },
        "dependencies": [
            {"source": "src/auth.py", "target": "src/tokens.py", "source_line": 3}
        ],
        "recent_events": [
            {
                "kind": "index.completed",
                "summary": "Indexed 12 files",
                "created_at": "2026-12-01 10:00:00",
            }
        ],
    }
    text = render_context(payload, max_chars=2000)

    assert text.startswith("# amom:demo")
    assert "12f" in text and "1.2kL" in text and "python:10" in text
    assert "q: auth login" in text
    assert "D src/auth.py -> src/tokens.py:3" in text
    assert "E index.completed: Indexed 12 files" in text
    assert "M #7 decision" in text


def test_recall_and_format_validation():
    payload = _payload()
    text = render_recall(payload["memories"], project="demo")
    assert text.startswith("# amom:demo · 1m")
    assert "M #7 decision" in text
    assert "short-lived access tokens" in text

    assert normalize_format(None) == "compact"
    assert normalize_format("JSON") == "json"
    assert normalize_format("locations") == "locations"
    with pytest.raises(ValueError, match="Unknown response format"):
        normalize_format("verbose")
