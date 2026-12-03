# RepoLens

A codebase question-answering engine built with Python 3.12, FastAPI, PostgreSQL + pgvector and tree-sitter. **RepoLens** indexes any public GitHub repository at a pinned commit and answers plain-English questions about it with **citations to the exact file and line range**. It combines code-aware chunking, hybrid vector + keyword search, a tool-using **agent mode**, and citation checking in code. By default it runs on Google's low-cost `gemini-3.1-flash-lite` and `gemini-embedding-2`; Claude is a one-setting switch.

> [!NOTE]
> **Reranking is off by default.** The default setup needs only a Gemini key, so the reranker is disabled and the default search strategy is `hybrid`. Add a Voyage AI key to enable `hybrid_rerank`.

---

## Table of Contents

- [Installation](#installation)
- [How to Use RepoLens](#how-to-use-repolens)
- [How It Works](#how-it-works)
- [Evaluation](#evaluation)
- [Configuration](#configuration)
- [Testing & CI](#testing--ci)
- [Deployment](#deployment)
- [Uninstalling](#uninstalling)
- [Tech Stack](#tech-stack)
- [License](#license)

For a beginner-friendly explanation of every concept and every file, see [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

---

## Installation

**Requirements:** Python 3.12+ with [uv](https://docs.astral.sh/uv/), Docker, `git`, and a [Gemini API key](https://aistudio.google.com/apikey) (the free tier is enough to try it).

### Option 1: Run Locally (Recommended)

```bash
git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env          # then set GEMINI_API_KEY=... in .env (never commit it)
make setup                    # install dependencies
make db-up                    # start PostgreSQL + pgvector in Docker
make db-init                  # create tables and indexes
make worker                   # terminal 1: background indexer
make dev                      # terminal 2: web app at http://localhost:8000
```

### Option 2: Run Everything with Docker

```bash
git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env          # add your GEMINI_API_KEY
docker compose --profile app up --build
```

---

## How to Use RepoLens

### Web UI

1. **Paste a GitHub URL** on the home page and watch indexing progress live (usually about a minute).
2. **Ask a question** in **RAG** mode (fast, one model call) or **Agent** mode (explores several files; better for "trace the flow" questions).
3. **Click a citation** to open the exact lines on GitHub, pinned to the indexed commit. Citations to code the model never saw are flagged.

### Command Line

| Command | Action |
| :--- | :--- |
| `repolens index <url>` | Index a repository (instant if that commit is already indexed) |
| `repolens ask <repo> "<question>" [--mode agent]` | Stream an answer with checked citations |
| `repolens search <repo> "<question>"` | Show what retrieval returns, with the rank from each stage |
| `repolens eval [--retrieval-only]` | Run the evaluation suite |
| `repolens repos` | List indexed repositories |
| `repolens db init [--reset]` | Create tables; `--reset` drops and recreates them |

### HTTP API

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/repos` | Submit `{"url": "..."}` for indexing |
| `GET` | `/api/repos/{id}/events` | Live indexing progress (Server-Sent Events) |
| `POST` | `/api/repos/{id}/ask` | `{"question", "mode": "rag" \| "agent"}` → streamed answer |
| `GET` | `/api/stats` | Usage, cost and latency |

Interactive API docs are at `http://localhost:8000/api/docs`.

---

## How It Works

```
+==========================================================================================+
|                              CLIENTS: BROWSER / CLI / HTTP                               |
+==========================================================================================+
                |                                                    |
                | GitHub URL                                         | Question
                v                                                    v
+-------------------------------------+         +========================================+
|  1. INTAKE                          |         |  4. HYBRID RETRIEVAL                   |
|  - Validate URL, pin commit SHA     |         |  - pgvector search by meaning (40)     |
|  - Safe shallow clone               |         |  - Full-text search by words (40)      |
|  - Skip deps, binaries, secrets     |         |  - Merge with Reciprocal Rank Fusion   |
+-------------------------------------+         +========================================+
                |                                          |                  |
                v                                          | RAG              | Agent
+-------------------------------------+                    v                  v
|  2. CHUNKING                        |         +-------------------+ +-------------------+
|  - tree-sitter: one chunk per       |         | 5. ANSWER         | | 6. AGENT LOOP     |
|    function, method or class        |         | - Top 8 chunks    | | - 5 read-only     |
|  - Context header + repo map        |         | - Streamed reply  | |   tools, <= 12    |
+-------------------------------------+         +-------------------+ |   steps           |
                |                                          |          +-------------------+
                v                                          +--------+---------+
+-------------------------------------+                             v
|  3. EMBED & STORE                   |         +========================================+
|  - gemini-embedding-2 (768 dims)    |         |  CITATION CHECK                        |
|  - One database transaction         |         |  - Every [path:start-end] must point   |
+-------------------------------------+         |    at lines the model actually saw     |
                |                               +========================================+
                v
+==========================================================================================+
|                    POSTGRESQL + PGVECTOR: repos, files, chunks, jobs, logs               |
+==========================================================================================+
```

### Indexing

1. **Intake**: only `https://github.com/<owner>/<repo>` URLs are accepted. The repo is pinned to an exact commit and shallow-cloned with no shell, no prompts and a timeout. Dependencies, binaries, symlinks and likely secrets are skipped, and repository code is never executed.
2. **Chunking**: tree-sitter splits Python, JavaScript, TypeScript, Go, Java and Rust into one chunk per function, method or class. Other files use 60-line windows. Each chunk gets a short header naming its repo, file and symbol, and a compact repo map is built for the prompt.
3. **Embed & store**: chunks become 768-number vectors with `gemini-embedding-2`, and everything is written to PostgreSQL in one transaction, so a failed run never leaves half an index.

### Answering

4. **Hybrid retrieval**: the question is searched by meaning (pgvector) and by exact words (Postgres full-text search, with `getUserById` split into `get user by id`). The two result lists are merged with Reciprocal Rank Fusion.
5. **RAG mode**: the best 8 chunks, with line numbers, go to the model, which must cite every claim as `[path:start-end]`. The answer streams to the browser.
6. **Agent mode**: the model uses five read-only tools (`search_code`, `read_file`, `list_directory`, `find_symbol`, `grep_code`) for up to 12 steps, and each tool call is shown live. If it runs out of steps, it answers from what it has read.

Finally, every citation is checked against the lines the model was actually shown. Valid ones become GitHub links; invalid ones are flagged.

### Safety

- Agent tools are read-only and bounded, paths can't escape the repo, and regex searches have a time limit.
- Prompts treat repository text as data, not instructions.
- Per-visitor rate limits and a daily spend cap (`DAILY_BUDGET_USD`) protect a public deployment. Client IPs are stored only as salted hashes.

### Project Structure

```
src/repolens/
├── ingest/          # GitHub clone, file filtering, chunking, repo map
├── embeddings/      # Gemini (default), Voyage, local and test embedders
├── retrieval/       # vector + keyword search, rank fusion, reranker
├── generation/      # Gemini and Claude clients, prompts, citations, RAG answers
├── agent/           # read-only tools and the agent loop
├── evals/           # datasets, metrics, LLM judge, reports
├── web/             # FastAPI app, streaming API, pages
└── db/              # schema and queries
```

---

## Evaluation

RepoLens includes 100 questions about five public repositories (Flask, FastAPI, Requests, Click, Express), each pinned to a commit and paired with the location of the right answer. It compares five strategies, each adding one idea: `baseline` (fixed-size chunks), `ast` (tree-sitter chunks), `hybrid` (plus keyword search), `hybrid_rerank` (plus a reranker) and `agent`.

| Strategy | Recall@5 | MRR | Answer pass rate | Citation validity | Cost / question |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `baseline` | TBD | TBD | TBD | TBD | TBD |
| `ast` | TBD | TBD | TBD | TBD | TBD |
| `hybrid` | TBD | TBD | TBD | TBD | TBD |
| `hybrid_rerank` | TBD | TBD | TBD | TBD | TBD |
| `agent` | TBD | TBD | TBD | TBD | TBD |

Results are filled in from real runs only.

```bash
uv run repolens eval --retrieval-only   # search quality only, no LLM calls
uv run repolens eval                    # the full suite (shows a cost estimate first)
```

See [evals/README.md](evals/README.md) for how the questions were made and scored.

---

## Configuration

Settings come from `.env` (see [`.env.example`](.env.example)). The main ones:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | — | Gemini API key (required) |
| `LLM_PROVIDER` / `LLM_MODEL` | `gemini` / `gemini-3.1-flash-lite` | Answer model; set `anthropic` and e.g. `claude-haiku-5-5` to use Claude |
| `EMBEDDING_MODEL` / `EMBEDDING_DIM` | `gemini-embedding-2` / `768` | Changing the size needs `repolens db init --reset` |
| `RERANK_PROVIDER` | `none` | `voyage` (with `VOYAGE_API_KEY`) or `local` |
| `DEFAULT_STRATEGY` | `hybrid` | Search strategy for RAG mode |
| `AGENT_MAX_STEPS` | `12` | Max tool rounds in agent mode |
| `DAILY_BUDGET_USD` | `5.00` | Stop answering once the day's spend passes this |

---

## Testing & CI

```bash
make test-unit   # fast, no network or API keys
make test        # unit + integration (needs Postgres from `make db-up`)
make lint        # ruff
```

153 tests run against fake models, so they never call a paid API. GitHub Actions runs lint, the full test suite against a real Postgres, and a Docker build on every push.

---

## Deployment

One Docker image runs both processes: the web server (the image's default command) and the worker (`repolens worker`), plus a PostgreSQL database with the `vector` extension. Set the variables from `.env.example` and run `repolens db init` once.

---

## Uninstalling

```bash
docker compose --profile app down -v   # stop containers and delete the database
cd .. && rm -rf repolens               # remove the project folder
```

---

## Tech Stack

**Python 3.12** · **FastAPI** · **PostgreSQL 16 + pgvector** · **tree-sitter** · **Google Gemini** · optional **Anthropic Claude** and **Voyage AI** · **Jinja2** · **Typer** · **pytest** · **ruff** · **Docker** · **GitHub Actions**

---

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
