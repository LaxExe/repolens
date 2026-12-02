"""The web API end to end: submit a repo, index it with the worker, ask, stream the answer."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from tests.fakes import text_response, tool_response

from repolens.web.app import create_app
from repolens.web.rate_limit import RateLimiter
from repolens.worker import Worker

pytestmark = pytest.mark.integration

URL = "https://github.com/acme/sample"


@pytest.fixture
def client(db):
    with TestClient(create_app()) as c:
        yield c


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if not lines:
            continue
        name = next(line[6:].strip() for line in lines if line.startswith("event:"))
        data = "\n".join(line[5:].strip() for line in lines if line.startswith("data:"))
        events.append((name, json.loads(data)))
    return events


def submit_and_index(client: TestClient) -> int:
    r = client.post("/api/repos", json={"url": URL})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued" and body["slug"] == "acme/sample"
    assert client.get(f"/api/repos/{body['repo_id']}").json()["status"] == "queued"
    assert Worker().run_once()
    return body["repo_id"]


def test_submit_index_and_ask(client, fake_github, fake_llm) -> None:
    repo_id = submit_and_index(client)

    status = client.get(f"/api/repos/{repo_id}").json()
    assert status["status"] == "ready"
    assert status["file_count"] > 0 and status["chunkers"] == ["ast"]
    assert [r["id"] for r in client.get("/api/repos").json()] == [repo_id]

    events = parse_sse(client.get(f"/api/repos/{repo_id}/events").text)
    assert [e for e, _ in events] == ["ready"]

    r = client.post(f"/api/repos/{repo_id}/ask", json={"question": "How does login work?"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    names = [e for e, _ in events]
    assert names[0] == "stage" and "sources" in names and "token" in names
    assert names[-1] == "done"
    done = events[-1][1]
    assert done["status"] == "ok" and done["valid_citations"] >= 1
    assert 'class="cite"' in done["html"]
    assert "".join(d["text"] for e, d in events if e == "token") == done["answer"]


def test_agent_mode_streams_tool_calls(client, fake_github, fake_llm) -> None:
    repo_id = submit_and_index(client)
    fake_llm.script = [
        tool_response(("find_symbol", {"name": "login"})),
        text_response("Login lives in AuthService.login."),
    ]
    r = client.post(
        f"/api/repos/{repo_id}/ask", json={"question": "Where is login?", "mode": "agent"}
    )
    events = parse_sse(r.text)
    tools = [d for e, d in events if e == "tool"]
    assert tools and tools[0]["name"] == "find_symbol"
    assert events[-1][0] == "done"


def test_resubmitting_a_fresh_repo_skips_github(client, fake_github, monkeypatch) -> None:
    repo_id = submit_and_index(client)

    def boom(*args, **kwargs):
        raise AssertionError("GitHub should not be contacted")

    monkeypatch.setattr("repolens.web.api.prepare_repo", boom)
    r = client.post("/api/repos", json={"url": URL + ".git"})
    assert r.status_code == 200
    assert r.json() == {"repo_id": repo_id, "slug": "acme/sample", "status": "ready"}


@pytest.mark.parametrize(
    "url", ["https://gitlab.com/a/b", "http://github.com/a/b", "file:///etc/passwd", "a"]
)
def test_invalid_urls_are_rejected(client, url) -> None:
    r = client.post("/api/repos", json={"url": url})
    assert r.status_code == 422


def test_ask_validation(client, fake_github, fake_llm) -> None:
    repo_id = submit_and_index(client)
    ask = f"/api/repos/{repo_id}/ask"
    assert client.post(ask, json={"question": "   "}).status_code == 422
    assert client.post(ask, json={"question": "x" * 1001}).status_code == 422
    assert client.post(ask, json={"question": "q", "mode": "magic"}).status_code == 422
    assert client.post(ask, json={"question": "q", "strategy": "nope"}).status_code == 422
    # `baseline` needs the fixed-window index, which web indexing doesn't build.
    r = client.post(ask, json={"question": "q", "strategy": "baseline"})
    assert r.status_code == 422 and "fixed" in r.json()["detail"]
    assert client.post("/api/repos/999/ask", json={"question": "q"}).status_code == 404


def test_ask_before_ready_is_409(client, fake_github) -> None:
    repo_id = client.post("/api/repos", json={"url": URL}).json()["repo_id"]
    r = client.post(f"/api/repos/{repo_id}/ask", json={"question": "q"})
    assert r.status_code == 409


def test_rate_limit(client, fake_github, fake_llm) -> None:
    repo_id = submit_and_index(client)
    client.app.state.ask_limiter = RateLimiter(1, "question")
    ask = f"/api/repos/{repo_id}/ask"
    assert client.post(ask, json={"question": "q"}).status_code == 200
    r = client.post(ask, json={"question": "q"})
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 0


def test_index_rate_limit(client, fake_github) -> None:
    client.app.state.index_limiter = RateLimiter(1, "indexing")
    assert client.post("/api/repos", json={"url": URL}).status_code == 202
    assert client.post("/api/repos", json={"url": URL}).status_code == 429


def test_budget_guard(client, fake_github, fake_llm, monkeypatch) -> None:
    repo_id = submit_and_index(client)
    monkeypatch.setattr("repolens.web.rate_limit.spend_today_usd", lambda: 1e9)
    r = client.post(f"/api/repos/{repo_id}/ask", json={"question": "q"})
    assert r.status_code == 503


def test_pages_stats_and_health(client, fake_github, fake_llm) -> None:
    repo_id = submit_and_index(client)
    client.post(f"/api/repos/{repo_id}/ask", json={"question": "How does login work?"})

    home = client.get("/")
    assert home.status_code == 200 and "acme/sample" in home.text
    assert "default-src 'self'" in home.headers["content-security-policy"]
    assert home.headers["x-request-id"]
    page = client.get(f"/repos/{repo_id}")
    assert page.status_code == 200 and 'data-status="ready"' in page.text
    assert client.get("/repos/999").status_code == 404
    assert client.get("/stats").status_code == 200

    stats = client.get("/api/stats").json()
    assert stats["ready_repos"] == 1
    assert stats["by_mode"][0]["mode"] == "rag" and stats["by_mode"][0]["questions"] == 1
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/static/app.js").status_code == 200
