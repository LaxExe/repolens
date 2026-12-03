# RepoLens 🔍

**Ask questions about any public GitHub repository and get answers that cite the exact lines of code.**

Paste a repo URL, wait for it to index, and ask things like *"How does authentication work?"* or *"Trace what happens from `requests.get()` to the bytes being sent."* RepoLens finds the relevant code with hybrid search, then answers with an LLM: Google's low-cost `gemini-3.1-flash-lite` by default, or Claude if you switch providers. Every claim links to the file and line range on GitHub, pinned to the exact commit that was indexed.

It's built as an applied **RAG and AI engineering** project: code-aware chunking with tree-sitter, hybrid vector + keyword retrieval, a reranker, an autonomous agent mode, and an evaluation harness that measures what each technique is actually worth.

> 🌐 **Live demo:** _coming soon_ · 🎥 **2-minute walkthrough:** _coming soon_ · 📖 **Deep dive:** [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)

<!-- Replace with a GIF of: paste URL → indexing progress → question → streamed answer with citations → agent steps -->
<!-- ![RepoLens demo](docs/demo.gif) -->

---

## Table of contents

- [Why this exists](#why-this-exists)
- [Features](#features)
- [Results](#results)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Usage](#usage)
- [Configuration](#configuration)
- [Evaluation methodology](#evaluation-methodology)
- [Design decisions and tradeoffs](#design-decisions-and-tradeoffs)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Deployment](#deployment)
- [Security](#security)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Tech stack](#tech-stack)
- [License](#license)

---

## Why this exists

Reading an unfamiliar codebase is one of the most time-consuming parts of software work: onboarding at a new job, evaluating a library, contributing to open source, or debugging a dependency. General chatbots answer questions about popular projects from memory, which means outdated or invented answers with no way to check them.

RepoLens takes the opposite approach:

- **It reads the actual code** at a specific commit; it doesn't rely on what a model remembers.
- **It shows its work.** Every claim cites `path:start-end`, and the citations are checked by code, not trusted blindly.
- **It's measured.** A 100-question eval over five pinned repositories shows how accurate each retrieval technique and the agent are, and what they cost.

---

## Features

**Indexing**
- 🔗 Index any public GitHub repo by URL (UI, CLI or API)
- 🌳 **AST-aware chunking** with tree-sitter: code is split at function, class and method boundaries for Python, JavaScript, TypeScript, Go, Java and Rust (fixed-size windows for other files; heading-based sections for Markdown)
- 🏷️ **Contextual chunk headers** (repo, file, symbol, signature) embedded with each chunk
- 🗺️ **Repo map**: a compact overview of the folder tree and key symbols included in every prompt
- ⚡ **Cached by commit SHA**: a repo at a given commit is indexed once, and re-requests are instant
- 🧵 **Background indexing** with live progress in the browser

**Retrieval and answering**
- 🔀 **Hybrid search**: pgvector semantic search + Postgres full-text search with code-identifier splitting
- 🧮 **Reciprocal Rank Fusion** to merge result lists
- 🎯 **Cross-encoder reranking** of the top candidates
- 💬 **Streaming answers** with `[path:start-end]` citations
- ✅ **Citation validation**: each citation is checked against the code the model was shown; valid ones become GitHub permalinks, invalid ones are flagged

**Agent mode**
- 🤖 The model explores the repo with read-only tools: `search_code`, `read_file`, `list_directory`, `find_symbol`, `grep_code`
- 👀 Each tool call is streamed to the UI live
- 🧱 Step and token budgets, output caps, and evidence tracking for citations

**Engineering**
- 📊 **Evaluation harness** comparing five strategies on retrieval recall, answer quality (calibrated LLM judge), citation validity, cost and latency
- 💸 **Cost and latency tracking** per question and per pipeline stage, with a `/stats` dashboard
- 🛡️ **Abuse protection**: per-IP rate limits and a global daily spend cap
- 🧪 Unit and integration tests, CI, Docker, one-command local setup

---

## Results

> Measured on **100 questions** across 5 repositories (Flask, FastAPI, Requests, Click, Express), each pinned to a fixed commit. See [Evaluation methodology](#evaluation-methodology).
> **Status: not run yet.** The full eval needs API keys and costs money, so the table stays `TBD` until `repolens eval` produces real numbers. Nothing here will be estimated.

| Strategy | Recall@5 | Recall@10 | MRR | Answer pass rate | Groundedness (1–5) | Citation validity | Cost / question | p50 latency | p95 latency |
|---|---|---|---|---|---|---|---|---|---|
| `baseline` (fixed chunks, vector only) | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `ast` (tree-sitter chunks, vector only) | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `hybrid` (+ keyword search, RRF) — **default** | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `hybrid_rerank` (+ reranker) | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `agent` (tool-using agent) | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

**By question category (pass rate)**

| Category | `hybrid_rerank` | `agent` |
|---|---|---|
| locate ("where is X?") | TBD | TBD |
| explain ("how does X work?") | TBD | TBD |
| flow ("trace X across files") | TBD | TBD |
| overview | TBD | TBD |

**LLM judge calibration:** the judge agreed with hand grading on TBD / 20 answers (run `repolens eval-calibrate`).

**Key findings:** _(write 3–4 bullets once the numbers are in, e.g. which technique gave the largest jump, where the agent wins, and the cost multiple.)_

---

## How it works

```
                 ┌─────────────────────────── INDEXING (worker) ───────────────────────────┐
 GitHub URL ─► validate ─► resolve commit ─► cached? ─► shallow clone ─► filter files
                ─► tree-sitter chunking ─► repo map ─► embed (gemini-embedding-2)
                ─► Postgres: files + chunks + vectors (HNSW) + full-text (GIN)

                 ┌─────────────────────────── ASKING (web) ────────────────────────────────┐
 Question ─► RAG:   vector search ─┐
                    keyword search ─┴─► RRF ─► rerank ─► top 8 chunks ─► LLM (streamed)
                                                               ─► validate citations ─► answer
          └► Agent: LLM ⇄ tools (search_code / read_file / list_directory / find_symbol / grep_code)
                                                               ─► validate citations ─► answer
```

1. **Indexing.** The repo is shallow-cloned at one commit. Junk (dependencies, build output, lockfiles, binaries, secrets) is filtered out. tree-sitter parses each file, and the code is cut into one chunk per function, method or class, each with a header naming its file, symbol and signature. Chunks are embedded with a code-specific embedding model and stored in PostgreSQL alongside a full-text index and the full file contents.
2. **Retrieval.** A question is searched two ways: by meaning (vector similarity) and by words (full-text search, with identifiers like `getUserById` split into `get user by id`). The two ranked lists are merged with Reciprocal Rank Fusion, and a cross-encoder reranker picks the best 8.
3. **Generation.** The chunks are shown to the model with line numbers, together with a short repo map. The model must cite every claim as `[path:start-end]`. The answer streams to the browser.
4. **Verification.** Citations are parsed and checked against the code the model actually saw, then rendered as permalinks to GitHub.
5. **Agent mode.** For multi-file questions, the model instead drives a loop of read-only tools (search, open files, find definitions, grep) within a step budget, then answers. Citations are validated against the lines it actually read.

A full beginner-friendly explanation of every concept and every file is in **[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)**.

---

## Quick start

### Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Docker (for PostgreSQL with pgvector)
- `git`
- A [Gemini API key](https://aistudio.google.com/apikey) (answers and embeddings; the free tier is enough to try it). Optional: an [Anthropic](https://console.anthropic.com/) key to answer with Claude, and a [Voyage AI](https://www.voyageai.com/) key for reranking

### Run locally

```bash
git clone https://github.com/<your-username>/repolens.git
cd repolens
cp .env.example .env          # then set GEMINI_API_KEY=... in .env (never commit it)
make setup                    # uv sync
make db-up                    # start Postgres + pgvector in Docker
make db-init                  # create tables and indexes
make worker                   # terminal 1: background indexer
make dev                      # terminal 2: web app at http://localhost:8000
```

### Or run everything with Docker

```bash
cp .env.example .env          # add your keys
docker compose --profile app up --build   # postgres + web + worker
```

Open http://localhost:8000, paste `https://github.com/pallets/click`, and ask a question once indexing finishes.

---

## Usage

### Web UI

1. Paste a GitHub URL on the home page (or click an example repo).
2. Watch the indexing progress (most small and medium repos take under a minute or two).
3. Ask a question. Choose **RAG** (fast and cheap) or **Agent** (explores multiple files; better for "trace the flow" questions).
4. Click any citation to jump to the exact lines on GitHub. Open **Sources** to see what was retrieved and how it ranked.

### CLI

```bash
# Index a repo (add --commit <sha> to pin a version; --with-baseline also builds fixed-size chunks for evals)
repolens index https://github.com/psf/requests

# See what retrieval returns, with the rank from each stage
repolens search psf/requests "where are retries configured" --strategy hybrid_rerank

# Ask a question
repolens ask psf/requests "How does Session.send pick a transport adapter?"
repolens ask psf/requests "Trace requests.get() down to the socket" --mode agent --show-sources

# Run the evaluation suite
repolens eval --retrieval-only                     # Recall@k and MRR only: no LLM calls, no cost
repolens eval --strategies baseline,ast,hybrid,hybrid_rerank,agent --yes
repolens eval-calibrate                            # compare the LLM judge with your own grades

# Other commands
repolens db init              # create tables and indexes (safe to re-run)
repolens db init --reset      # drop and recreate them (after changing EMBEDDING_DIM)
repolens repos                # list indexed repos
repolens worker               # run the background indexer
make dev                      # run the web server with auto-reload
```

### HTTP API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/repos` | `{"url": "https://github.com/owner/repo"}` → `{"repo_id", "slug", "status"}`. `200` if a ready index exists (one indexed in the last 24 hours is reused without contacting GitHub), `202` if an indexing job was queued |
| `GET` | `/api/repos` | Recently indexed repos |
| `GET` | `/api/repos/{id}` | Status, counts, progress |
| `GET` | `/api/repos/{id}/events` | Server-Sent Events stream of indexing progress |
| `POST` | `/api/repos/{id}/ask` | `{"question", "mode": "rag" \| "agent", "strategy"?}` → SSE stream of `stage`, `sources`, `tool`, `token`, `done`, `error` events |
| `GET` | `/api/stats` | Usage, cost and latency aggregates |
| `GET` | `/healthz` | Health check |

Errors: `404` unknown repo, `409` asking before indexing finishes, `422` invalid URL, question or strategy (questions are at most 1,000 characters), `429` rate limited (with `Retry-After`), `503` daily budget reached. Interactive docs are at `/api/docs`.

Example:

```bash
curl -N -X POST http://localhost:8000/api/repos/1/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Where are cookies attached to outgoing requests?", "mode": "rag"}'
```

---

## Configuration

All settings come from environment variables (see [`.env.example`](.env.example)). The most important ones:

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | — | Google Gemini API key (answers and embeddings) |
| `LLM_PROVIDER` | `gemini` | `gemini` or `anthropic` |
| `ANTHROPIC_API_KEY` | — | Only for `LLM_PROVIDER=anthropic` |
| `VOYAGE_API_KEY` | — | Only for the Voyage embedder or reranker |
| `DATABASE_URL` | local Docker Postgres | PostgreSQL connection string |
| `LLM_MODEL` / `JUDGE_MODEL` | `gemini-3.1-flash-lite` | Model used for answers, the agent and the eval judge (with Anthropic, e.g. `claude-haiku-5-5`) |
| `LLM_EFFORT_RAG` / `LLM_EFFORT_AGENT` | `medium` / `high` | Reasoning effort (Gemini thinking level), a cost vs. thoroughness tradeoff |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` | `gemini` / `gemini-embedding-2` / `768` | Also `voyage` or `local`. Changing the size needs `repolens db init --reset` |
| `RERANK_PROVIDER` | `none` | `none`, `local` or `voyage` |
| `DEFAULT_STRATEGY` | `hybrid` | Retrieval strategy for RAG mode (`hybrid_rerank` once a reranker is set) |
| `FINAL_TOP_K` | `8` | Chunks given to the model |
| `AGENT_MAX_STEPS` | `12` | Max tool-use rounds in agent mode |
| `MAX_REPO_SIZE_MB` / `MAX_FILES` | `200` / `5000` | Indexing limits |
| `DAILY_BUDGET_USD` | `5.00` | Refuse new questions once the day's spend passes this |
| `RATE_LIMIT_ASK_PER_HOUR` / `RATE_LIMIT_INDEX_PER_HOUR` | `30` / `5` | Per-visitor limits |
| `TRUST_PROXY` | `false` | Use `X-Forwarded-For` for the client IP (only behind a proxy you control) |
| `IP_HASH_SALT` | random per process | Salt for hashing client IPs in logs and rate limits |

---

## Evaluation methodology

Most RAG demos stop at "it seems to work". RepoLens measures it.

**Dataset.** 100 questions over five repositories, each pinned to a commit: 32 `locate`, 41 `explain`, 22 `flow` (multi-file) and 5 `overview`. Every question has **expected locations** (file + symbol or line range) and a **reference answer**. Many questions describe behaviour without naming identifiers, to test semantic retrieval.

The questions and reference answers were drafted by Claude while reading the source at the pinned commits. Every expected location is checked by a script (`scripts/check_datasets.py`) against the same AST chunker the index uses. A human review of the reference answers is still recommended; see [evals/README.md](evals/README.md).

**Strategies.** An ablation in which each row adds exactly one idea:

| Strategy | Chunking | Vector | Keyword + RRF | Reranker | Agent tools |
|---|---|---|---|---|---|
| `baseline` | 60-line windows | ✓ | | | |
| `ast` | tree-sitter | ✓ | | | |
| `hybrid` | tree-sitter | ✓ | ✓ | | |
| `hybrid_rerank` | tree-sitter | ✓ | ✓ | ✓ | |
| `agent` | tree-sitter | ✓ (tool) | ✓ (tool) | ✓ (tool) | ✓ |

**Metrics.**
- **Recall@5 / Recall@10 / MRR**: did retrieval surface the expected code, and how high?
- **Answer pass rate**: an LLM judge scores correctness, groundedness and completeness (1–5) against the reference answer and the cited code; *pass* = correctness ≥ 4 and groundedness ≥ 4.
- **Citation validity**: the share of citations pointing to lines the model was actually shown, checked in code.
- **Cost per question** and **p50 / p95 latency**.

**Keeping the eval honest.**
- The judge can be **calibrated** against 20 hand-graded answers (`repolens eval-calibrate`), and the agreement rate is reported.
- Commits are pinned so results are reproducible.
- **Training-data leakage** is a real risk with famous repos (the model may "know" Flask). The groundedness score and citation validation penalise answers not supported by the retrieved code.
- Results are cached by question, strategy and config hash, so the suite is cheap to re-run after changes.

Reports are written to `evals/results/<timestamp>/report.md`.

---

## Design decisions and tradeoffs

**PostgreSQL + pgvector instead of a dedicated vector database.**
One system holds relational data, vectors (HNSW index), full-text search (GIN index), the job queue and logs. That means fewer moving parts and transactional writes during indexing. A dedicated vector store becomes worth it at a much larger scale than one repo per query.

**AST chunking over fixed-size chunks.**
Functions and classes are the natural units of code. Fixed windows split them and mix unrelated code. The `baseline` vs `ast` rows measure the difference.

**Hybrid retrieval with Reciprocal Rank Fusion.**
Code questions mix concepts ("retry logic") with exact identifiers (`max_retries`). RRF merges rankings without needing to normalise scores that are on different scales.

**Rerank only the top 40.**
Cross-encoders are accurate but slower. Cheap retrieval narrows the field first, so reranking adds precision at a small latency cost.

**Contextual chunk headers.**
A method body alone often doesn't mention its file or class. Prepending repo, path, symbol and signature before embedding gives the models that context.

**Our own agent loop instead of a framework or hosted agent.**
Writing the loop ourselves (on the Gemini or Anthropic API, behind one small interface) keeps tools local to our database and gives full control over step budgets, logging, evidence tracking and fair comparison with RAG. Hosted options such as Anthropic's Managed Agents were considered; they'd make sense if the agent needed a sandbox to run code.

**Citations validated in code.**
Asking a model to cite is not enough, because models can produce plausible-looking references. Validating citations against the evidence turns "trust me" into something checkable, and gives us a metric.

**File contents stored in the database.**
The web process and agent tools never touch the disk clone, so the clone is deleted right after indexing and the web and worker can run on separate machines.

**Postgres-backed job queue (`FOR UPDATE SKIP LOCKED`).**
Avoids adding Redis/Celery for a workload of a few jobs per minute, while still supporting multiple workers.

**Server-rendered UI with a little vanilla JS.**
The project is about the AI pipeline, not frontend tooling. Jinja templates plus one small script handle streaming and keep the stack all Python.

---

## Project structure

```
repolens/
├── src/repolens/
│   ├── config.py, models.py, cli.py, worker.py
│   ├── db/              # schema.sql, connection pool, all SQL queries
│   ├── ingest/          # GitHub clone, file filtering, tree-sitter + fixed chunkers, repo map, pipeline
│   ├── embeddings/      # Gemini, Voyage, local and fake embedders
│   ├── retrieval/       # tokenizer, vector + keyword search, RRF, reranker, strategies, retriever
│   ├── generation/      # Gemini and Claude clients, prompts, context builder, citations, RAG answerer
│   ├── agent/           # read-only tools and the agent loop
│   ├── observability/   # cost table, stage timers, query logging
│   ├── evals/           # datasets, metrics, LLM judge, runner, reports
│   └── web/             # FastAPI app, API + SSE, pages, templates, static
├── evals/datasets/      # eval questions (YAML, pinned commits); see evals/README.md
├── scripts/             # check_datasets.py: verify expected locations without a database
├── tests/               # unit + integration tests, fakes, sample repo fixture
├── docs/HOW_IT_WORKS.md # step-by-step explanation of every concept and file
├── BUILD_PLAN.md        # the full build specification
├── Dockerfile, docker-compose.yml, Makefile, pyproject.toml
```

What every file does is documented in [docs/HOW_IT_WORKS.md § Every file, explained](docs/HOW_IT_WORKS.md#11-every-file-explained).

---

## Testing

```bash
make test-unit       # fast, no network, no API keys (fake embedder, reranker and LLM)
make test            # unit + integration (needs Postgres from `make db-up`; skipped without it)
make lint            # ruff
```

The integration tests index a small multi-language fixture repo into a real Postgres with pgvector, run retrieval, drive the agent loop with a scripted fake model, and exercise the HTTP API end to end, including streaming and rate limiting. Security tests cover path escapes, a catastrophically backtracking regex and a prompt-injection file in the fixture repo. CI runs everything on every push.

---

## Deployment

The same Docker image runs both processes:

- **Web:** the image's default command, `uvicorn repolens.web.app:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers` (runs as a non-root user, with a `/healthz` healthcheck)
- **Worker:** `repolens worker`
- **Database:** managed PostgreSQL with the `vector` extension enabled

Locally, `docker compose --profile app up --build` runs the same setup (each service runs `repolens db init` first, which is idempotent).

On Render: create a PostgreSQL instance, a Web Service and a Background Worker from this repo, set the environment variables from `.env.example` (including a conservative `DAILY_BUDGET_USD`, and `TRUST_PROXY=true` since Render sits behind a proxy), run `repolens db init` once, and pre-index the demo repos.

---

## Security

Indexed repositories are treated as **untrusted input**:

- Only `https://github.com/<owner>/<repo>` URLs are accepted, checked with strict patterns.
- `git` runs without a shell, with timeouts, no credential prompts, no submodules, no LFS, and the file protocol disabled. Clones go to a temporary directory that is always deleted.
- Repository code is **never executed or imported**, only read as text. Symlinks are skipped, and likely secret files (`.env`, keys, certificates) are not indexed.
- Agent tools are **read-only** and bounded (lines per read, matches per grep, regex length, files scanned, and a time limit that aborts runaway regexes). Paths are normalised and confined to the repo.
- Prompts mark repository content as data, not instructions, to limit prompt injection. Because tools have no side effects, the worst case is a poor answer, and citation validation exposes it.
- Model output is rendered as Markdown with raw HTML disabled; streamed text is inserted with `textContent` only, and pages send a strict Content-Security-Policy.
- Per-client rate limits and a global daily spend cap protect the public deployment. Client IPs are stored only as salted hashes. API keys come only from environment variables.

---

## Limitations

- Public GitHub repositories only, within the size limits.
- AST chunking supports Python, JavaScript, TypeScript, Go, Java and Rust; other languages use fixed-size windows.
- Answers reflect source code only, not runtime behaviour, configuration in deployment, or issues and PR discussions.
- Very large monorepos exceed the default limits.
- The LLM judge is imperfect even after calibration; retrieval metrics are the most objective numbers.
- Rate limiting is in-memory, so it's per process.

---

## Roadmap

- [ ] HyDE / query rewriting as an extra retrieval strategy
- [ ] Incremental re-indexing of changed files on new commits
- [ ] `find_callers` call-graph tool for the agent
- [ ] Follow-up questions with conversation memory
- [ ] Route questions to RAG or agent automatically based on category
- [ ] Fine-tuned open-source embedding model compared with `voyage-code-3`
- [ ] Browser extension: "Ask RepoLens" on any GitHub page

---

## Tech stack

**Python 3.12** · **FastAPI** · **PostgreSQL 16 + pgvector** · **psycopg 3** · **tree-sitter** · **Google Gemini** (`google-genai` SDK: `gemini-3.1-flash-lite`, `gemini-embedding-2`) · optional **Anthropic Claude** and **Voyage AI** · **Jinja2** · **Typer + Rich** · **pytest** · **ruff** · **Docker** · **GitHub Actions** · **Render**

---

## License

MIT
