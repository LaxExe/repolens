"""Identifier splitting and question terms for keyword search."""

from __future__ import annotations

import pytest

from repolens.models import Chunk
from repolens.retrieval.tokenize import (
    build_search_text,
    expand,
    question_terms,
    split_identifier,
    to_tsquery,
)


@pytest.mark.parametrize(
    ("ident", "parts"),
    [
        ("getUserByID", ["get", "user", "by", "id"]),
        ("get_user_by_id", ["get", "user", "by", "id"]),
        ("HTTPServer", ["http", "server"]),
        ("parse-json-body", ["parse", "json", "body"]),
        ("SESSION_COOKIE_NAME", ["session", "cookie", "name"]),
        ("utf8Decode", ["utf", "8", "decode"]),
        ("x", ["x"]),
    ],
)
def test_split_identifier(ident: str, parts: list[str]) -> None:
    assert split_identifier(ident) == parts


def test_expand_keeps_joined_form() -> None:
    assert expand("getUser") == ["getuser", "get", "user"]
    assert expand("login") == ["login"]


def test_question_terms() -> None:
    terms = question_terms("How does the AuthService.login method verify the password?")
    assert terms == ["authservice", "auth", "service", "login", "verify", "password"]
    assert question_terms("what is this?") == []


def test_question_terms_are_tsquery_safe() -> None:
    terms = question_terms("drop table'); -- | & ! :* <-> 'x'")
    assert all(t.isalnum() for t in terms)
    assert to_tsquery(["a", "b"]) == "a | b"


def test_build_search_text() -> None:
    chunk = Chunk(
        path="app/auth_service.py", language="python", kind="method", symbol_name="checkPassword",
        parent_symbol="AuthService", signature="def checkPassword(self, pw):", start_line=1,
        end_line=2, content="return hash(pw) == self.stored_hash", embed_text="", chunker="ast",
    )  # fmt: skip
    high, body = build_search_text(chunk)
    assert "checkpassword" in high.split() and "password" in high.split()
    assert "authservice" in high.split()
    assert "storedhash" in body.split() and "stored" in body.split()
