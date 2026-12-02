"""Talking to GitHub safely: URL validation, repo metadata, commit resolution and cloning.

Indexed repositories are untrusted input. This module only ever accepts
`https://github.com/<owner>/<repo>` URLs, runs `git` without a shell and with timeouts, and
never runs any code from the repository.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from repolens.config import get_settings
from repolens.models import RepoRef

log = logging.getLogger(__name__)

OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class InvalidRepoURL(ValueError):
    """The text is not an acceptable public GitHub repository URL."""


class RepoRejected(ValueError):
    """The repository exists but cannot be indexed (private, too large, ...)."""


@dataclass(frozen=True)
class RepoMeta:
    default_branch: str | None
    size_kb: int | None
    description: str | None
    private: bool
    archived: bool


def parse_github_url(text: str) -> RepoRef:
    """Validate and normalise a GitHub URL into a RepoRef.

    Accepts `https://github.com/owner/repo` with an optional `.git`, trailing slash or extra
    path (e.g. `/tree/main/src`, which is ignored). Also accepts the short form `owner/repo`.
    """
    text = (text or "").strip()
    if not text:
        raise InvalidRepoURL("Empty URL")

    if "://" not in text and re.fullmatch(r"[^/\s]+/[^/\s]+", text):
        owner, name = text.split("/")
    else:
        parts = urlsplit(text)
        if parts.scheme != "https":
            raise InvalidRepoURL("Only https://github.com URLs are supported")
        if parts.username or parts.password or parts.port:
            raise InvalidRepoURL("URLs with credentials or ports are not allowed")
        if (parts.hostname or "").lower() not in {"github.com", "www.github.com"}:
            raise InvalidRepoURL("Only github.com repositories are supported")
        segments = [s for s in parts.path.split("/") if s]
        if len(segments) < 2:
            raise InvalidRepoURL("URL must look like https://github.com/<owner>/<repo>")
        owner, name = segments[0], segments[1]

    if name.endswith(".git"):
        name = name[: -len(".git")]
    if not OWNER_RE.fullmatch(owner):
        raise InvalidRepoURL(f"Invalid GitHub owner: {owner!r}")
    if not REPO_RE.fullmatch(name) or name in {".", ".."}:
        raise InvalidRepoURL(f"Invalid repository name: {name!r}")
    return RepoRef(owner=owner, name=name)


def validate_sha(sha: str) -> str:
    sha = sha.strip().lower()
    if not SHA_RE.fullmatch(sha):
        raise ValueError("Commit must be a full 40-character hex SHA")
    return sha


def fetch_metadata(ref: RepoRef, client: httpx.Client | None = None) -> RepoMeta | None:
    """Look up the repo on the GitHub API. Returns None if the API is unavailable.

    Raises RepoRejected for private, missing or oversized repositories.
    """
    settings = get_settings()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "repolens"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    own_client = client is None
    client = client or httpx.Client(timeout=10)
    try:
        resp = client.get(f"https://api.github.com/repos/{ref.owner}/{ref.name}", headers=headers)
    except httpx.HTTPError as exc:
        log.warning("GitHub API unavailable (%s); continuing without metadata", exc)
        return None
    finally:
        if own_client:
            client.close()

    if resp.status_code == 404:
        raise RepoRejected(f"{ref.slug} was not found or is private")
    if resp.status_code in (403, 429):
        log.warning("GitHub API rate limited; continuing without metadata")
        return None
    if resp.status_code != 200:
        log.warning("GitHub API returned %s; continuing without metadata", resp.status_code)
        return None

    data = resp.json()
    meta = RepoMeta(
        default_branch=data.get("default_branch"),
        size_kb=data.get("size"),
        description=data.get("description"),
        private=bool(data.get("private")),
        archived=bool(data.get("archived")),
    )
    if meta.private:
        raise RepoRejected(f"{ref.slug} is private; only public repositories can be indexed")
    if meta.size_kb is not None and meta.size_kb > settings.max_repo_size_mb * 1024:
        raise RepoRejected(
            f"{ref.slug} is {meta.size_kb // 1024} MB; the limit is {settings.max_repo_size_mb} MB"
        )
    return meta


def _git_env() -> dict[str, str]:
    import os

    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "TMPDIR"}}
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",  # never wait for a username/password prompt
            "GIT_LFS_SKIP_SMUDGE": "1",  # don't download large LFS files
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    return env


_GIT_SAFETY = ["-c", "protocol.file.allow=never", "-c", "core.symlinks=false"]


def _git(args: list[str], cwd: Path | None = None) -> str:
    timeout = get_settings().clone_timeout_seconds
    # Why: a fixed argument list with shell=False, so nothing in a URL can run as a command.
    result = subprocess.run(
        ["git", *_GIT_SAFETY, *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def resolve_commit(ref: RepoRef, sha: str | None = None) -> str:
    """Return the commit to index: the given SHA (validated) or the current HEAD."""
    if sha:
        return validate_sha(sha)
    out = _git(["ls-remote", ref.https_url, "HEAD"])
    first = out.strip().split()
    if not first or not SHA_RE.fullmatch(first[0]):
        raise RuntimeError(f"Could not resolve HEAD for {ref.slug}")
    return first[0]


def clone_at_commit(ref: RepoRef, sha: str, dest: Path) -> Path:
    """Shallow-fetch exactly one commit into `dest` (no history, no submodules)."""
    dest.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q"], cwd=dest)
    _git(["remote", "add", "origin", ref.https_url], cwd=dest)
    _git(["fetch", "-q", "--depth", "1", "--no-tags", "origin", validate_sha(sha)], cwd=dest)
    _git(["checkout", "-q", "--detach", "FETCH_HEAD"], cwd=dest)
    return dest


@contextmanager
def temporary_clone(ref: RepoRef, sha: str) -> Iterator[Path]:
    """Clone into a temp directory that is always deleted afterwards."""
    base = get_settings().work_dir
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"{ref.owner}-{ref.name}-", dir=base))
    try:
        yield clone_at_commit(ref, sha, tmp / "repo")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
