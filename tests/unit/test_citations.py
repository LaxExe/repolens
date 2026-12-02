"""Citations are parsed, validated against evidence, linked, and rendered safely."""

from __future__ import annotations

from repolens.generation.citations import (
    ParsedCitation,
    github_url,
    parse_citations,
    render_answer_html,
    validate,
)
from repolens.models import EvidenceRange


def test_parse_variants() -> None:
    text = (
        "Login is in [app/auth.py:44-49] and [`app/db.py`:8]. "
        "Both: [app/auth.py:1-4, web/server.js:6-9]. Dup [app/auth.py:44-49]. "
        "Not citations: [a link](http://x.com) [note] [x:y] [.github/workflows/ci.yml:3]"
    )
    assert parse_citations(text) == [
        ParsedCitation("app/auth.py", 44, 49),
        ParsedCitation("app/db.py", 8, 8),
        ParsedCitation("app/auth.py", 1, 4),
        ParsedCitation("web/server.js", 6, 9),
        ParsedCitation(".github/workflows/ci.yml", 3, 3),
    ]


def test_validate_reasons() -> None:
    parsed = [
        ParsedCitation("app/auth.py", 44, 49),  # valid
        ParsedCitation("app/auth.py", 100, 110),  # real lines, not shown to the model
        ParsedCitation("nope.py", 1, 2),  # unknown file
        ParsedCitation("app/auth.py", 500, 510),  # past end of file
    ]
    evidence = [EvidenceRange("app/auth.py", 40, 50)]
    result = validate(parsed, evidence, {"app/auth.py": 161}, owner="o", name="n", sha="s" * 40)
    assert [c.valid for c in result] == [True, False, False, False]
    assert [c.reason for c in result] == [None, "not_in_evidence", "unknown_file", "bad_range"]
    assert result[0].url == f"https://github.com/o/n/blob/{'s' * 40}/app/auth.py#L44-L49"


def test_github_url_single_line() -> None:
    assert github_url("o", "n", "abc", "a.py", 3, 3).endswith("a.py#L3")


def test_render_html_links_and_escapes() -> None:
    text = "Uses **hashing** [app/auth.py:44-49] and [bad.py:1]. <script>alert(1)</script>"
    parsed = parse_citations(text)
    cites = validate(parsed, [EvidenceRange("app/auth.py", 1, 60)], {"app/auth.py": 161},
                     owner="o", name="n", sha="abc")  # fmt: skip
    html = render_answer_html(text, cites)
    assert "<strong>hashing</strong>" in html
    assert 'href="https://github.com/o/n/blob/abc/app/auth.py#L44-L49"' in html
    assert 'class="cite invalid"' in html and "unknown_file" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
