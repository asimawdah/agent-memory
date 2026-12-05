from __future__ import annotations

from amom.search import (
    category_boost,
    category_importance,
    estimate_tokens,
    fts_query,
    jaccard,
    make_snippet,
    normalize_category,
    query_terms,
    split_identifier,
    token_set,
    truncate_text,
)


def test_split_identifier_handles_camel_and_snake_case():
    assert split_identifier("AuthService.login_user") == [
        "Auth",
        "Service",
        "login",
        "user",
    ]
    assert split_identifier("HTTPServer2") == ["HTTP", "Server", "2"]
    assert split_identifier("already_simple") == ["already", "simple"]


def test_query_terms_keep_exact_identifiers_and_remove_stopwords():
    terms = query_terms("How does AuthService login work?")
    assert terms[0] == "AuthService"
    assert "Auth" in terms
    assert "Service" in terms
    assert "login" in terms
    assert "how" not in [term.casefold() for term in terms]
    assert "does" not in [term.casefold() for term in terms]


def test_query_terms_are_bounded_and_safe():
    assert query_terms("") == []
    assert query_terms("!!! ???") == []
    assert len(query_terms(" ".join(f"word{index}" for index in range(100)))) <= 16


def test_fts_query_quotes_terms_and_escapes_quotes():
    assert fts_query(["AuthService", 'say"hi']) == '"AuthService" OR "say""hi"'


def test_make_snippet_centers_the_first_match_and_reports_the_line():
    content = "\n".join(
        ["header"] * 10
        + ["class AuthService:", "    def login(self):", "        pass"]
        + ["tail"] * 10
    )
    snippet, start = make_snippet(
        content, ["AuthService"], start_line=1, max_lines=9, max_chars=500
    )
    assert "class AuthService:" in snippet
    assert start == 8
    assert len(snippet.splitlines()) <= 9


def test_make_snippet_truncates_long_text_and_keeps_a_marker():
    snippet, _ = make_snippet(
        "x" * 5000, ["x"], start_line=4, max_lines=40, max_chars=200
    )
    assert len(snippet) <= 200
    assert snippet.endswith("…")


def test_truncate_text_prefers_a_word_boundary():
    value = truncate_text("alpha beta gamma delta epsilon zeta eta theta", 40)
    assert value.endswith("…")
    assert len(value) <= 40
    assert "theta" not in value


def test_estimate_tokens_is_conservative():
    assert estimate_tokens("") == 1
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 40) == 10


def test_categories_are_normalized_and_ranked():
    assert normalize_category("ADR") == "decision"
    assert normalize_category("gotcha") == "pitfall"
    assert normalize_category("  ") == "note"
    assert category_importance("decision") > category_importance("progress")
    assert category_boost("decision") > category_boost("note")


def test_token_set_and_jaccard_detect_near_duplicates():
    left = token_set("Use dependency injection for services")
    right = token_set("Use dependency injection for services!")
    assert jaccard(left, right) == 1.0
    assert jaccard(token_set("alpha beta"), token_set("gamma delta")) == 0.0
    assert jaccard(set(), set()) == 0.0
