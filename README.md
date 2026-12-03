# RepoLens

A codebase question-answering engine built with Python 3.12, FastAPI, PostgreSQL + pgvector and tree-sitter. **RepoLens** indexes any public GitHub repository at a pinned commit and answers plain-English questions about it with **citations to the exact file and line range**. It combines code-aware chunking, hybrid vector + keyword retrieval, an autonomous tool-using **agent mode**, and citation validation in code. A 100-question evaluation harness measures what each technique is worth. By default it runs on Google's low-cost `gemini-3.1-flash-lite` and `gemini-embedding-2`; Claude is a one-setting switch.

> [!WARNING]
> **Evaluation results are not in yet.** The results table below stays `TBD` until a real `repolens eval` run produces numbers; nothing in it is estimated. The Gemini provider is covered by unit tests against a stubbed client but has not yet been exercised against the live Gemini API.

> [!NOTE]
> **Reranking is off by default.** The default setup uses only a Gemini key, so the cross-encoder reranker is disabled (`RERANK_PROVIDER=none`) and the default strategy is `hybrid`. Add a Voyage AI key to enable `hybrid_rerank`.

---

## Table of Contents

- [Documentation](#documentation)
- [Installation](#installation)
- [Requirements & API Keys](#requirements--api-keys)
- [How to Use RepoLens](#how-to-use-repolens)
- [RAG Mode & Agent Mode](#rag-mode--agent-mode)
- [Complete System Architecture & How It Works](#complete-system-architecture--how-it-works)
  - [High-Level Architecture Diagram](#high-level-architecture-diagram)
  - [Pipeline 1: Repository Intake & Security Gating](#pipeline-1-repository-intake--security-gating)
  - [Pipeline 2: AST-Aware Chunking & Repo Map](#pipeline-2-ast-aware-chunking--repo-map)
  - [Pipeline 3: Embedding & Transactional Storage](#pipeline-3-embedding--transactional-storage)
  - [Pipeline 4: Hybrid Retrieval & Rank Fusion](#pipeline-4-hybrid-retrieval--rank-fusion)
  - [Pipeline 5: Grounded Generation & Citation Validation](#pipeline-5-grounded-generation--citation-validation)
  - [Pipeline 6: The Agent Tool Loop](#pipeline-6-the-agent-tool-loop)
  - [Pipeline 7: Streaming Web Layer & Abuse Protection](#pipeline-7-streaming-web-layer--abuse-protection)
  - [Pipeline 8: Provider Abstraction Layer](#pipeline-8-provider-abstraction-layer)
- [Evaluation Harness & Results](#evaluation-harness--results)
- [Key Features](#key-features)
- [Configuration & Settings](#configuration--settings)
- [Design Decisions & Tradeoffs](#design-decisions--tradeoffs)
- [Testing](#testing)
- [Continuous Integration (CI)](#continuous-integration-ci)
- [Deployment](#deployment)
- [Limitations](#limitations)
- [Uninstalling](#uninstalling)
- [Tech Stack](#tech-stack)
- [License](#license)

---

## Documentation

- **Beginner-friendly deep dive (every concept and every file):** [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)
- **Short explainer:** [docs/RepoLens_How_It_Works.md](docs/RepoLens_How_It_Works.md)
- **Evaluation datasets and methodology:** [evals/README.md](evals/README.md)
- **Interactive API docs (when running):** `http://localhost:8000/api/docs`

---

## Installation

### Option 1: Run Locally (Recommended)

```bash
git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env          # then set GEMINI_API_KEY=... in .env (never commit it)
make setup                    # uv sync
make db-up                    # start PostgreSQL + pgvector in Docker
make db-init                  # create tables and indexes
make worker                   # terminal 1: background indexer
make dev                      # terminal 2: web app at http://localhost:8000
```

---

### Option 2: Run Everything with Docker

```bash
git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env          # add your GEMINI_API_KEY
docker compose --profile app up --build   # postgres + web + worker
```

Each service runs `repolens db init` (idempotent) before starting.

---

### Option 3: Command Line Only

After Option 1's `make setup`, `make db-up` and `make db-init`:

```bash
uv run repolens index https://github.com/psf/requests
uv run repolens ask psf/requests "How are redirects followed?"
```

---

## Requirements & API Keys

- **Python**: 3.12+ with [uv](https://docs.astral.sh/uv/)
- **Docker**: for PostgreSQL 16 with the `pgvector` extension
- **git**: used for shallow clones of the repositories being indexed

### API Keys

| Key | Required | Used for |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yes | Answers, agent mode, the eval judge and embeddings. Get one at [Google AI Studio](https://aistudio.google.com/apikey); the free tier is enough to try it |
| `ANTHROPIC_API_KEY` | No | Only with `LLM_PROVIDER=anthropic` (answering with Claude) |
| `VOYAGE_API_KEY` | No | Only for the Voyage embedder or the cross-encoder reranker |
| `GITHUB_TOKEN` | No | Raises the GitHub API rate limit for repository lookups |

Keys are read only from environment variables or `.env`, which is git-ignored. Never paste a key into an issue, a commit or a chat; if one leaks, revoke it and create a new one.

---

## How to Use RepoLens

### Everyday Workflow (Web UI)

1. **Paste a repository URL** on the home page (`https://github.com/<owner>/<repo>`), or pick an example repo.
2. **Watch indexing progress** stream live. Most small and medium repositories finish in about a minute. A repository indexed in the last 24 hours is reused instantly.
3. **Ask a question** and choose **RAG** (fast, one model call) or **Agent** (explores multiple files; better for "trace the flow" questions).
4. **Follow the citations.** Every `[path:start-end]` is a GitHub permalink pinned to the indexed commit. Citations to code the model never saw are flagged.
5. **Open Sources** to see what retrieval returned and how each chunk ranked at each stage.

### Command Line

| Command | Action |
| :--- | :--- |
| `repolens index <url> [--commit <sha>] [--with-baseline]` | Index a repo (instant if that commit is already indexed); `--with-baseline` also builds fixed-size chunks for evals |
| `repolens search <repo> "<question>" [--strategy <name>]` | Show retrieval results with the rank from each stage |
| `repolens ask <repo> "<question>" [--mode agent] [--show-sources]` | Stream an answer with validated citations |
| `repolens eval [--retrieval-only] [--strategies ...]` | Run the evaluation suite and write a report |
| `repolens eval-calibrate` | Compare the LLM judge with your own grades |
| `repolens repos` | List indexed repositories |
| `repolens worker` | Run the background indexing worker |
| `repolens db init [--reset]` | Create tables (safe to re-run); `--reset` drops and recreates them |

### HTTP API

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/repos` | `{"url": "..."}` → `{"repo_id", "slug", "status"}`; `200` if a ready index exists, `202` if a job was queued |
| `GET` | `/api/repos` | Recently indexed repositories |
| `GET` | `/api/repos/{id}` | Status, counts and progress |
| `GET` | `/api/repos/{id}/events` | Server-Sent Events stream of indexing progress |
| `POST` | `/api/repos/{id}/ask` | `{"question", "mode": "rag" \| "agent", "strategy"?}` → SSE stream of `stage`, `sources`, `tool`, `token`, `done`, `error` events |
| `GET` | `/api/stats` | Usage, cost and latency aggregates |
| `GET` | `/healthz` | Health check |

Errors: `404` unknown repo, `409` asking before indexing finishes, `422` invalid URL, question (max 1,000 characters) or strategy, `429` rate limited (with `Retry-After`), `503` daily budget reached.

```bash
curl -N -X POST http://localhost:8000/api/repos/1/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Where are cookies attached to outgoing requests?", "mode": "rag"}'
```

---

## RAG Mode & Agent Mode

RepoLens has two answering engines behind the same interface:

1. **RAG Mode (default)**:
   - One retrieval pass (vector + keyword search, fused with RRF), then a single streamed model call over the best 8 chunks.
   - Fast and cheap. Best for *locate* and *explain* questions.

2. **Agent Mode**:
   - The model drives a loop of five read-only tools: `search_code`, `read_file`, `list_directory`, `find_symbol` and `grep_code`.
   - Each tool call streams to the UI live, so you can watch the investigation.
   - Bounded to 12 steps and a total token budget. When a budget runs out, a final call with tools disabled forces an answer from what was read, and the answer is marked `budget_reached`.
   - Best for *flow* questions that cross several files.

---

## Complete System Architecture & How It Works

RepoLens is built around one requirement: **an answer must be checkable**. Every stage is designed so a claim can be traced back to the exact lines of code it came from, at the exact commit that was indexed.

---

### High-Level Architecture Diagram

```
+====================================================================================================+
|                                     CLIENTS: BROWSER / CLI / HTTP                                  |
+====================================================================================================+
                    |                                                       |
                    | POST /api/repos (GitHub URL)                          | POST /api/repos/{id}/ask
                    v                                                       v
+====================================================================================================+
|                       PIPELINE 7: FASTAPI WEB LAYER (SSE, RATE LIMITS, BUDGET)                     |
+====================================================================================================+
                    |                                                       |
                    | index_jobs row (FOR UPDATE SKIP LOCKED)               | question
                    v                                                       v
+-------------------------------------------+      +============================================+
|  PIPELINE 1: INTAKE & SECURITY GATING     |      |      PIPELINE 4: HYBRID RETRIEVAL          |
|  - Strict GitHub URL patterns             |      |  - Query embedding (task: code retrieval)  |
|  - Pin commit SHA, size limits            |      |  - pgvector HNSW cosine search (top 40)    |
|  - Shallow clone: no shell, no prompts,   |      |  - Postgres full-text search (top 40)      |
|    no submodules, no LFS, timeout         |      |  - Reciprocal Rank Fusion (k = 60)         |
|  - Skip deps, binaries, symlinks, secrets |      |  - Optional cross-encoder rerank           |
+-------------------------------------------+      +============================================+
                    |                                          |                     |
                    v                                          | RAG                 | Agent
+-------------------------------------------+                  v                     v
|  PIPELINE 2: AST CHUNKING & REPO MAP      |      +----------------------+  +----------------------+
|  - tree-sitter: Py, JS, TS, Go, Java, Rust|      | PIPELINE 5: GROUNDED |  | PIPELINE 6: AGENT    |
|  - One chunk per function/method/class    |      | GENERATION           |  | TOOL LOOP            |
|  - Contextual headers (repo/file/symbol)  |      | - Top 8 chunks +     |  | - 5 read-only tools  |
|  - Fixed 60-line fallback, Markdown by    |      |   line numbers       |  | - <= 12 steps        |
|    heading                                |      | - Repo map in prompt |  | - Token budget       |
+-------------------------------------------+      | - Streamed answer    |  | - Evidence tracking  |
                    |                              +----------------------+  +----------------------+
                    v                                          |                     |
+-------------------------------------------+                  +----------+----------+
|  PIPELINE 3: EMBED & STORE                |                             |
|  - gemini-embedding-2, 768 dims, batched  |                             v
|  - One transaction: files + chunks +      |      +============================================+
|    vectors (HNSW) + full-text (GIN)       |      |          CITATION VALIDATION               |
+-------------------------------------------+      |  - Parse every [path:start-end]            |
                    |                              |  - Check against lines actually shown      |
                    v                              |  - Valid -> GitHub permalink at commit SHA |
+====================================================================================================+
|                         POSTGRESQL 16 + PGVECTOR (single source of truth)                          |
|        repos | files (full text) | chunks (vector + tsvector) | index_jobs | query_logs             |
+====================================================================================================+
```

---

### Pipeline 1: Repository Intake & Security Gating

Indexed repositories are treated as **untrusted input**.

1. **URL Validation**:
   - Only `https://github.com/<owner>/<repo>` is accepted, checked against strict patterns.
   - The GitHub API resolves the default branch to an exact 40-character commit SHA. Private and oversized repositories are rejected (`MAX_REPO_SIZE_MB`, default 200).
   - If the same repository was indexed within 24 hours, the existing index is reused without contacting GitHub.
2. **Job Queue**:
   - A row is written to `index_jobs`. Workers claim jobs with `SELECT ... FOR UPDATE SKIP LOCKED`, so several workers can share one Postgres-backed queue without Redis or Celery.
3. **Hardened Shallow Clone**:
   - `git` runs without a shell, with a timeout (`CLONE_TIMEOUT_SECONDS`, default 180), no credential prompts, no submodules, no LFS and the `file://` protocol disabled.
   - Only the pinned commit is fetched into a temporary directory that is always deleted afterwards.
4. **File Filtering**:
   - Dependency and build directories, lockfiles, minified files, binaries, symlinks, files over `MAX_FILE_BYTES` and likely secrets (`.env`, keys, certificates) are skipped.
   - Repository code is **never executed or imported**, only read as text.

---

### Pipeline 2: AST-Aware Chunking & Repo Map

1. **tree-sitter Parsing**:
   - Python, JavaScript, TypeScript, Go, Java and Rust are parsed into syntax trees, and code is cut at function, method and class boundaries.
   - Large classes become a `class_header` chunk (class line, docstring, fields) plus one chunk per method. Oversized definitions are split at 120 lines with a 20-line overlap.
   - JavaScript assignment-style definitions (`app.handle = function () {}`, `View.prototype.lookup = ...`) are recognised as named symbols.
2. **Fallback Chunking**:
   - Other files use 60-line windows; Markdown is split by heading.
3. **Contextual Chunk Headers**:
   - Before embedding, each chunk is prefixed with its repository, file path and language, qualified symbol name and kind, and signature. A method body on its own rarely says what class or file it belongs to.
4. **Repo Map**:
   - A compact overview (folder tree to depth 3, the top 40 files with up to 8 symbols each, and the first 40 lines of the README, capped at about 2,000 tokens) is included in every prompt so the model knows the project's layout.

---

### Pipeline 3: Embedding & Transactional Storage

1. **Embedding**:
   - Chunks are embedded with Gemini's `gemini-embedding-2` at 768 dimensions, in batches of up to 100 texts.
   - Documents are prefixed `title: none | text:` and queries `task: code retrieval | query:`, following Google's guidance for this model. Vectors are L2-normalised.
   - Rate limits and server errors are retried with exponential backoff.
2. **Atomic Write**:
   - Files (full text), chunks, vectors and a keyword index are written in **one transaction**, so a failed run never leaves half an index.
   - Because full file contents live in the database, the web process and agent tools never touch the disk, and the clone is deleted immediately.
3. **Indexes**:
   - `chunks_embedding_hnsw`: HNSW with `vector_cosine_ops` for nearest-neighbour search.
   - `chunks_tsv_gin`: GIN over a `tsvector` for full-text search.

---

### Pipeline 4: Hybrid Retrieval & Rank Fusion

| Stage | Engine | Candidates | Purpose |
| :--- | :--- | :--- | :--- |
| **Vector search** | pgvector HNSW (cosine) | 40 | Finds code by meaning ("retry logic" matches code that never says "retry") |
| **Keyword search** | Postgres full-text search | 40 | Finds exact identifiers; `getUserById` is split into `get user by id` |
| **Fusion** | Reciprocal Rank Fusion, `k = 60` | merged | Combines rankings by position, no score normalisation needed |
| **Rerank** (optional) | Voyage `rerank-2.5` or a local cross-encoder | top 40 → 8 | Slower, more precise re-scoring of the shortlist |

Retrieval strategies are named recipes, so evals can compare them one idea at a time: `baseline`, `ast`, `hybrid` (default) and `hybrid_rerank`.

---

### Pipeline 5: Grounded Generation & Citation Validation

1. **Pre-flight Checks**:
   - The repository must be `ready`, the client must be under its hourly limit, and the day's spend must be under `DAILY_BUDGET_USD`.
2. **Context Building**:
   - The best 8 chunks are formatted with file paths and line numbers, trimmed to a 14,000-token budget, and placed after the repo map.
3. **Generation**:
   - The system prompt requires a `[path:start-end]` citation for every claim and marks repository text as **data, not instructions**, to limit prompt injection.
   - The answer streams token by token over Server-Sent Events.
4. **Citation Validation**:
   - Every citation is parsed and checked against the line ranges the model was actually shown.
   - Valid citations become GitHub permalinks pinned to the commit SHA; invalid ones are flagged in the UI and counted in the eval.
5. **Logging**:
   - The question, per-stage timings, token usage and estimated cost are saved to `query_logs`.

---

### Pipeline 6: The Agent Tool Loop

```
                         [ Question + Repo Map + Tool Schemas ]
                                          |
                                          v
                                  [ Model Response ]
                                          |
                  +-----------------------+-----------------------+
                  |                                               |
                  | stop_reason = tool_use                        | stop_reason = end_turn
                  v                                               v
       [ Run Read-Only Tools ]                           [ Final Answer ]
       search_code / read_file /                                  |
       list_directory / find_symbol /                             |
       grep_code                                                  |
                  |                                               |
                  | Record evidence (line ranges shown)           |
                  v                                               |
       [ Tool Results -> Model ]                                  |
                  |                                               |
                  | Step <= 12 and tokens within budget?          |
                  +----- yes: loop                                |
                  |                                               |
                  | no                                            |
                  v                                               |
       [ Final call, tools disabled ] --> answer marked           |
                                          budget_reached          |
                                          |                       |
                                          +-----------+-----------+
                                                      |
                                                      v
                                   [ Validate citations against evidence ]
```

- **Strict Tool Schemas**: every argument is required, so calls are always complete. Sentinel values mean "use the default": `read_file` with `end_line: 0` reads up to 250 lines; `grep_code` with `path_prefix: ""` searches everything.
- **Bounded Tools**: at most 250 lines per read, 15 search results, 50 grep matches across at most 2,000 files, and 200-character patterns. Regexes run under a 3-second total time limit, so a catastrophically backtracking pattern is simply stopped.
- **Path Confinement**: paths are normalised; absolute paths, `~` and `..` are refused.
- **Evidence Tracking**: every line range any tool returned is recorded. A citation to lines the agent never read is marked invalid.
- **No Side Effects**: tools only read from the database, so the worst outcome of a prompt injection in repository content is a poor answer, which citation validation exposes.

---

### Pipeline 7: Streaming Web Layer & Abuse Protection

1. **App Factory**:
   - `create_app()` opens and closes the database pool in its lifespan, adds request IDs, `nosniff`, `Referrer-Policy` and a strict Content-Security-Policy.
2. **Server-Sent Events Bridge**:
   - Answer and progress generators are blocking, so they run in a producer thread that feeds an `asyncio.Queue`. A keep-alive comment is sent every 15 seconds, and the producer stops when the client disconnects.
   - Streamed text is inserted in the browser with `textContent` only; the final answer is rendered from Markdown with raw HTML disabled.
3. **Abuse Protection**:
   - Token-bucket rate limits per client: 30 questions and 5 indexing requests per hour by default.
   - Client IPs are stored only as salted hashes. `X-Forwarded-For` is trusted only with `TRUST_PROXY=true`.
   - A global daily spend cap (`DAILY_BUDGET_USD`, default $5.00) returns `503` once reached.

---

### Pipeline 8: Provider Abstraction Layer

The core never imports a model SDK directly. Every model sits behind a small interface, so providers are swapped with settings:

```
repolens/
├── generation/
│   ├── llm.py               # LLMClient interface, get_llm(), Anthropic client
│   └── gemini_llm.py        # Gemini client (default)
├── embeddings/
│   ├── base.py              # Embedder interface
│   ├── gemini.py            # gemini-embedding-2 (default)
│   ├── voyage.py            # voyage-code-3 (optional)
│   ├── local.py             # open-source model on your machine (optional)
│   └── fake.py              # deterministic vectors for tests
└── retrieval/reranker.py    # voyage | local | none | fake
```

- **Gemini translation**: tool schemas become function declarations; Gemini's own model turns are sent back unchanged so their thought signatures survive across agent steps; effort maps to a thinking level; `tool_choice: none` maps to function-calling mode `NONE`; thinking tokens are counted as output for cost tracking.
- **Error mapping**: rate limits and server errors become retryable errors; missing or invalid keys produce a clear message instead of a stack trace.

---

### Project Structure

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
├── evals/datasets/      # 100 eval questions (YAML, pinned commits)
├── scripts/             # check_datasets.py: verify expected answer locations
├── tests/               # unit + integration tests, fakes, sample repo fixture
├── docs/                # HOW_IT_WORKS.md and the short explainer
└── Dockerfile, docker-compose.yml, Makefile, pyproject.toml
```

What every file does is documented in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

---

## Evaluation Harness & Results

**Dataset**: 100 questions over five repositories (Flask, FastAPI, Requests, Click, Express), 20 each, every repository pinned to one commit. Mix: 32 *locate*, 41 *explain*, 22 *flow* (multi-file) and 5 *overview*. Each question lists the expected locations (file plus symbol or line range) and a reference answer. The questions were drafted by Claude while reading the source; `scripts/check_datasets.py` verifies every expected location against the same AST chunker the index uses. A human review of the reference answers is still recommended.

**Strategies** (each row adds exactly one idea):

| Strategy | Chunking | Vector | Keyword + RRF | Reranker | Agent tools |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `baseline` | 60-line windows | ✓ | | | |
| `ast` | tree-sitter | ✓ | | | |
| `hybrid` (default) | tree-sitter | ✓ | ✓ | | |
| `hybrid_rerank` | tree-sitter | ✓ | ✓ | ✓ | |
| `agent` | tree-sitter | ✓ (tool) | ✓ (tool) | ✓ (tool) | ✓ |

**Results** (status: not run yet):

| Strategy | Recall@5 | Recall@10 | MRR | Answer pass rate | Groundedness (1–5) | Citation validity | Cost / question | p50 latency | p95 latency |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `baseline` | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `ast` | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `hybrid` | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `hybrid_rerank` | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| `agent` | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

**Metrics**:
- **Recall@5 / Recall@10 / MRR**: did retrieval surface the expected code, and how high?
- **Answer pass rate**: an LLM judge scores correctness, groundedness and completeness (1–5); *pass* = correctness ≥ 4 and groundedness ≥ 4.
- **Citation validity**: the share of citations pointing to lines the model was actually shown.
- **Cost per question** and **p50 / p95 latency**.

**Running it**:

```bash
uv run repolens eval --retrieval-only        # Recall@k and MRR only: no LLM calls, nearly free
uv run repolens eval --limit 5               # a quick paid smoke test
uv run repolens eval                         # everything (prints a cost estimate first)
uv run repolens eval-calibrate               # spot-check the judge against your own grades
```

Reports are written to `evals/results/<timestamp>/report.md` and `results.json`. Per-case results are cached by question, strategy and configuration hash, so re-runs only pay for what changed.

---

## Key Features

- **Citations You Can Check**: every claim cites `[path:start-end]`, validated in code and linked to GitHub at the indexed commit.
- **AST-Aware Chunking**: tree-sitter splits code at function, method and class boundaries for six languages.
- **Hybrid Retrieval**: pgvector semantic search plus Postgres full-text search with identifier splitting, merged with Reciprocal Rank Fusion.
- **Autonomous Agent Mode**: five read-only tools, live tool-call streaming, step and token budgets, evidence tracking.
- **Live Streaming**: indexing progress and answers stream to the browser over Server-Sent Events.
- **Cached by Commit**: a repository at a given commit is indexed once; repeat requests are instant.
- **Measured, Not Assumed**: a 100-question eval compares five strategies on recall, answer quality, citation validity, cost and latency.
- **Cost & Latency Tracking**: per question and per pipeline stage, with a `/stats` dashboard.
- **Low-Cost by Default**: Gemini Flash-Lite and Gemini embeddings; switch to Claude or Voyage with one setting.
- **Hardened Against Untrusted Repos**: no code execution, confined paths, bounded tools, regex time limits, prompt-injection-aware prompts.
- **Abuse Protection**: per-client rate limits, hashed IPs and a global daily spend cap.

---

## Configuration & Settings

All settings come from environment variables or `.env` (see [`.env.example`](.env.example)):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | — | Google Gemini API key (answers and embeddings) |
| `LLM_PROVIDER` | `gemini` | `gemini` or `anthropic` |
| `LLM_MODEL` / `JUDGE_MODEL` | `gemini-3.1-flash-lite` | Model for answers, the agent and the eval judge (with Anthropic, e.g. `claude-haiku-5-5`) |
| `LLM_EFFORT_RAG` / `LLM_EFFORT_AGENT` | `medium` / `high` | Reasoning effort (Gemini thinking level) |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` / `EMBEDDING_DIM` | `gemini` / `gemini-embedding-2` / `768` | Also `voyage` or `local`. Changing the size needs `repolens db init --reset` |
| `RERANK_PROVIDER` | `none` | `none`, `local` or `voyage` |
| `DEFAULT_STRATEGY` | `hybrid` | Retrieval strategy for RAG mode (`hybrid_rerank` once a reranker is set) |
| `FINAL_TOP_K` | `8` | Chunks given to the model |
| `CONTEXT_TOKEN_BUDGET` | `14000` | Token budget for retrieved code in the prompt |
| `AGENT_MAX_STEPS` / `AGENT_MAX_INPUT_TOKENS` | `12` / `300000` | Agent budgets |
| `MAX_REPO_SIZE_MB` / `MAX_FILES` / `MAX_FILE_BYTES` | `200` / `5000` / `300000` | Indexing limits |
| `DAILY_BUDGET_USD` | `5.00` | Refuse new questions once the day's spend passes this |
| `RATE_LIMIT_ASK_PER_HOUR` / `RATE_LIMIT_INDEX_PER_HOUR` | `30` / `5` | Per-client limits |
| `TRUST_PROXY` | `false` | Use `X-Forwarded-For` for the client IP (only behind a proxy you control) |
| `IP_HASH_SALT` | random per process | Salt for hashing client IPs |

### Switching Models

| To use | Set in `.env` |
| :--- | :--- |
| Claude instead of Gemini | `LLM_PROVIDER=anthropic`, `LLM_MODEL=claude-haiku-5-5`, `JUDGE_MODEL=claude-haiku-5-5`, `ANTHROPIC_API_KEY=...` |
| A different Gemini model | `LLM_MODEL=gemini-3.5-flash-lite` (or any other Gemini model) |
| A reranker | `RERANK_PROVIDER=voyage`, `VOYAGE_API_KEY=...`, `DEFAULT_STRATEGY=hybrid_rerank` |
| A different vector size | `EMBEDDING_DIM=...`, then `uv run repolens db init --reset` and index again |

If the database's vector size and `EMBEDDING_DIM` disagree, `repolens db init` says so instead of failing later.

---

## Design Decisions & Tradeoffs

- **PostgreSQL + pgvector instead of a dedicated vector database**: one system holds relational data, vectors, full-text search, the job queue and logs, with transactional writes during indexing.
- **AST chunking over fixed-size chunks**: functions and classes are the natural units of code; the `baseline` vs `ast` rows measure the difference.
- **Hybrid retrieval with RRF**: code questions mix concepts ("retry logic") with exact identifiers (`max_retries`); RRF merges rankings without normalising scores on different scales.
- **Our own agent loop**: written directly on the model APIs behind one small interface, which keeps tools local to the database and gives full control over budgets, logging, evidence tracking and a fair comparison with RAG.
- **Citations validated in code**: asking a model to cite is not enough; checking citations against the evidence makes answers verifiable and gives a metric.
- **Postgres-backed job queue**: `FOR UPDATE SKIP LOCKED` avoids Redis/Celery for a few jobs per minute while still supporting multiple workers.
- **Server-rendered UI with vanilla JavaScript**: the project is about the AI pipeline, so Jinja templates plus one small script keep the stack all Python.

---

## Testing

```bash
make test-unit       # fast, no network, no API keys (fake embedder, reranker and LLM)
make test            # unit + integration (needs Postgres from `make db-up`)
make lint            # ruff check + format check
```

153 tests. Integration tests index a small multi-language fixture repository into a real Postgres with pgvector, run retrieval, drive the agent loop with a scripted fake model, and exercise the HTTP API end to end, including streaming and rate limiting. Security tests cover path escapes, a catastrophically backtracking regex and a planted prompt-injection file. The Gemini client and embedder are tested against a stubbed SDK, so no test ever calls a paid API.

---

## Continuous Integration (CI)

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs on every push and pull request:

- **`test`**: installs with uv, runs `ruff check`, `ruff format --check` and the full pytest suite against a `pgvector/pgvector:pg16` service container.
- **`docker`**: builds the production image to catch packaging regressions.

---

## Deployment

The same Docker image runs both processes:

- **Web**: the image's default command, `uvicorn repolens.web.app:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers`, running as a non-root user with a `/healthz` healthcheck.
- **Worker**: `repolens worker`.
- **Database**: managed PostgreSQL with the `vector` extension enabled.

On Render: create a PostgreSQL instance, a Web Service and a Background Worker from this repository, set the variables from `.env.example` (including a conservative `DAILY_BUDGET_USD` and `TRUST_PROXY=true`), run `repolens db init` once, and pre-index the demo repositories.

---

## Limitations

- Public GitHub repositories only, within the size limits.
- AST chunking covers Python, JavaScript, TypeScript, Go, Java and Rust; other languages use fixed-size windows.
- Answers reflect source code only, not runtime behaviour, deployment configuration, or issue and PR discussions.
- The LLM judge is imperfect even after calibration; retrieval metrics are the most objective numbers.
- Rate limiting is in memory, so it applies per process.

---

## Uninstalling

```bash
# Stop the containers and delete the database volume (all indexed data)
docker compose --profile app down -v

# Remove the project folder and its virtual environment
cd .. && rm -rf repolens

# Optional: remove leftover temporary clones
rm -rf /tmp/repolens
```

---

## Tech Stack

**Python 3.12** · **FastAPI** · **PostgreSQL 16 + pgvector** · **psycopg 3** · **tree-sitter** · **Google Gemini** (`google-genai`: `gemini-3.1-flash-lite`, `gemini-embedding-2`) · optional **Anthropic Claude** and **Voyage AI** · **Jinja2** · **Typer + Rich** · **pytest** · **ruff** · **Docker** · **GitHub Actions**

---

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
