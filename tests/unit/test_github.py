"""URL validation must accept real GitHub repo URLs and reject everything else."""

from __future__ import annotations

import pytest

from repolens.ingest.github import InvalidRepoURL, parse_github_url, validate_sha


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        ("https://github.com/pallets/flask", "pallets/flask"),
        ("https://github.com/pallets/flask/", "pallets/flask"),
        ("https://github.com/pallets/flask.git", "pallets/flask"),
        ("https://github.com/pallets/flask/tree/main/src", "pallets/flask"),
        ("https://www.github.com/psf/requests", "psf/requests"),
        ("  https://github.com/fastapi/fastapi  ", "fastapi/fastapi"),
        ("pallets/click", "pallets/click"),
        ("https://github.com/a-b/c.d_e-f", "a-b/c.d_e-f"),
    ],
)
def test_valid_urls(url: str, slug: str) -> None:
    assert parse_github_url(url).slug == slug


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://github.com/pallets/flask",
        "git@github.com:pallets/flask.git",
        "ssh://git@github.com/pallets/flask",
        "file:///etc/passwd",
        "/home/user/repo",
        "https://gitlab.com/pallets/flask",
        "https://github.com.evil.com/pallets/flask",
        "https://user:pass@github.com/pallets/flask",
        "https://github.com:8443/pallets/flask",
        "https://github.com/pallets",
        "https://github.com/-bad/flask",
        "https://github.com/pallets/..",
        "https://github.com/pallets/fl ask",
        "https://github.com/pallets/flask;rm -rf",
        "../../etc",
    ],
)
def test_invalid_urls(url: str) -> None:
    with pytest.raises(InvalidRepoURL):
        parse_github_url(url)


def test_validate_sha() -> None:
    assert validate_sha("A" * 40) == "a" * 40
    for bad in ["abc", "g" * 40, "a" * 39, "a" * 41, "HEAD"]:
        with pytest.raises(ValueError):
            validate_sha(bad)
