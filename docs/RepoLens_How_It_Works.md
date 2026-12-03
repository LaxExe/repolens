# RepoLens: How It Works

## What RepoLens does

RepoLens lets you paste any public GitHub repository and ask questions about its code in plain English, getting answers that cite the exact files and lines. For example: "How does Flask turn a view's return value into a response?" returns an explanation with links like `src/flask/app.py:1267-1340`.

It does four jobs:

1. **Indexes a repository.** It downloads the code at one fixed commit, splits it into functions and classes, and stores it in a searchable database.
2. **Answers questions.** It finds the relevant code and has an AI model write an answer from that code only, streaming it word by word to the browser.
3. **Checks its own citations.** Every `[file:lines]` reference in an answer is checked in code against what the model was actually shown. References it never saw are marked as unverified.
4. **Measures itself.** An evaluation suite of 100 questions over five real repositories scores how often the right code is found, how good the answers are, and what each answer costs.

There are two ways to answer. **RAG mode** searches once and answers in one model call: fast and cheap. **Agent mode** lets the model explore the repository with tools (search, open files, find definitions) over several steps: slower, but better for questions that span many files.

The project lives in a public GitHub repository, [LaxExe/repolens](https://github.com/LaxExe/repolens). It is written in Python, runs as a website plus a background worker, and stores everything in PostgreSQL.

## RAG and the key ideas

**RAG (retrieval-augmented generation)** means: find the relevant material first, then have the AI answer from it. An AI model doesn't know a repository it has never seen, and a whole codebase is too big to paste into one prompt. So, like an open-book exam, we look up the right pages and hand only those to the model.

Every RAG system has two phases. **Indexing** happens once per repository: prepare the material so it can be searched. **Querying** happens per question: search, then answer.

| Idea | What it means here | Why it matters |
| --- | --- | --- |
| Chunk | One searchable piece of code, usually one function, method or class | Small enough to search precisely, whole enough to make sense |
| AST chunking | Splitting code with tree-sitter, a real parser, at function and class boundaries | Fixed-size cuts split functions in half and mix unrelated code |
| Embedding | A list of numbers that captures a text's meaning; similar meanings give nearby vectors | Lets "retry logic" find code that never uses the word "retry" |
| Vector search | Finding the chunks whose embeddings are closest to the question's | Search by meaning |
| Keyword search | Postgres full-text search on words, with `getUserById` split into `get user by id` | Search by exact names, which meaning-search can miss |
| Hybrid search + RRF | Running both searches and merging the two rankings with Reciprocal Rank Fusion | Gets the strengths of both without comparing scores on different scales |
| Reranking | A slower, more careful model re-scores the top 40 candidates | Better precision at small cost; optional |
| Context window | How much text the model reads at once; we send the best 8 chunks within a token budget | Keeps answers focused and cheap |
| Agent | The model calls tools in a loop (search, read file, grep) and decides what to look at next | Handles questions that span many files |
| Citation validation | Checking each `[path:start-end]` against the lines the model was shown | Turns "trust me" into something checkable |
| Evaluation | Scoring the system on fixed questions with known answers | Proves which techniques actually help |

## Step by step: indexing a repository

Indexing turns a GitHub URL into searchable rows in PostgreSQL, and runs in a background worker so the website never waits on it. Most small and medium repositories finish in about a minute.

1. **You paste a URL.** The web app accepts only `https://github.com/<owner>/<repo>`, checked with strict patterns. If the same repo was indexed in the last 24 hours, it is reused straight away.
2. **Resolve the commit.** It asks GitHub for the repo's details (rejecting private or oversized repos) and pins the exact commit SHA. Every answer is tied to that commit, so links never drift.
3. **Queue a job.** A row goes into the `index_jobs` table. The worker picks it up with `FOR UPDATE SKIP LOCKED`, which lets several workers share one queue safely.
4. **Shallow clone.** `git` downloads only that one commit into a temporary folder, with no shell, no prompts, no submodules and a timeout. The folder is always deleted afterwards.
5. **Filter files.** Dependencies, build output, lockfiles, binaries, minified files, huge files, symlinks and likely secrets (`.env`, keys) are skipped.
6. **Chunk the code.** tree-sitter parses each file in Python, JavaScript, TypeScript, Go, Java or Rust, and cuts it into one chunk per function, method or class. Big classes become a header chunk plus one chunk per method. Other files fall back to 60-line windows, and Markdown is split by headings.
7. **Add context headers.** Each chunk gets a short header before it is embedded, naming the repo, file, symbol and signature. A method body on its own often doesn't say what class or file it belongs to.
8. **Build a repo map.** A short overview of the folder tree, key definitions and the start of the README. It goes into every prompt so the model knows the project's layout.
9. **Embed.** Every chunk is turned into a 768-number vector by Gemini's `gemini-embedding-2` model, sent in batches.
10. **Store.** Files (full text), chunks, vectors and a keyword index are written to PostgreSQL in one transaction, so a failed run never leaves half an index. The repo is marked `ready`.

While this runs, the web page shows a live progress bar fed by Server-Sent Events from `/api/repos/{id}/events`.

## Step by step: answering a question

There are two ways to answer. **RAG mode** is fast and cheap: find the code, then answer in one model call. **Agent mode** lets the model explore the repo with tools over several steps, which helps with questions that span many files.

### RAG mode

1. **Checks first.** The repo must be `ready`, the visitor must be under their hourly limit, and the day's spending must be under `DAILY_BUDGET_USD`.
2. **Embed the question.** It becomes a 768-number vector with Gemini, prefixed `task: code retrieval | query:` so the model knows it is a search query.
3. **Vector search.** PostgreSQL's pgvector index (HNSW) returns the 40 chunks whose meaning is closest to the question.
4. **Keyword search.** PostgreSQL full-text search returns the 40 best matches for the exact words, which catches identifiers such as `rebuild_auth` that meaning-based search can miss.
5. **Merge (RRF).** Reciprocal Rank Fusion combines the two ranked lists by position, so a chunk ranked well by both rises to the top.
6. **Rerank (optional).** A cross-encoder can re-score the candidates. The default Gemini setup has no reranker, so the merged list is used as is.
7. **Build the context.** The best 8 chunks are formatted with file paths and line numbers, trimmed to a token budget, and placed after the repo map.
8. **Ask the model.** `gemini-3.1-flash-lite` gets a system prompt that requires a citation like `[src/app.py:10-24]` for every claim, and treats repo text as data, not instructions.
9. **Stream.** Words arrive in the browser as they are written, over Server-Sent Events.
10. **Check citations.** Each citation is checked against the lines the model was actually shown. Valid ones become GitHub links pinned to the commit; invalid ones are marked.
11. **Log.** The question, timings, tokens and estimated cost are saved to `query_logs`.

### Agent mode

The model gets five read-only tools: `search_code`, `read_file`, `list_directory`, `find_symbol` and `grep_code`.

1. Send the question, the repo map and the tool list.
2. The model asks for one or more tool calls, for example `find_symbol("send")`.
3. RepoLens runs them against the database (never the internet, never your files) and sends the results back.
4. Repeat until the model writes an answer, for at most 12 steps.
5. If it runs out of steps or tokens, one last call with tools switched off asks it to answer from what it has read. The answer is marked as stopped early.
6. Every line range a tool returned is recorded as evidence. A citation to lines the model never saw is marked invalid.

The browser shows each tool call live, so you can watch the investigation.

## How quality is measured (the eval harness)

RepoLens comes with a test set so changes can be judged with numbers rather than impressions.

- **100 questions** about five public repositories (Flask, FastAPI, Requests, Click and Express), 20 each, every repo pinned to one commit.
- **Four kinds of question:** 32 *locate* ("where is X?"), 41 *explain* ("how does X work?"), 22 *flow* (a path across several functions) and 5 *overview*.
- **Each question lists the right answer's location** (file plus symbol, or a line range) and a short reference answer.
- The questions were drafted by Claude while reading the code. A script (`scripts/check_datasets.py`) confirmed every expected location exists. A human read of the reference answers is still recommended.

| Measure | What it tells you |
| --- | --- |
| Recall@5 / Recall@10 | Did the right code appear in the top 5 / 10 results? |
| MRR | How high the first right result ranked (1.0 = always first) |
| Answer pass rate | Share of answers a judge model rated correct |
| Groundedness (1–5) | Whether the answer sticks to the code it was shown |
| Citation validity | Share of citations that point at lines actually shown |
| Cost and latency | Dollars per question; median and 95th-percentile time |

The five strategies compared are `baseline` (fixed 60-line chunks, vector search), `ast` (tree-sitter chunks), `hybrid` (plus keyword search and RRF, the default), `hybrid_rerank` (plus a reranker) and `agent`.

`repolens eval --retrieval-only` measures only search quality and makes no model calls, so it is nearly free. Results are cached per question, so re-runs only pay for what changed. The results table in the README stays `TBD` until a real run fills it in.

## Technologies used

| Technology | Role in RepoLens |
| --- | --- |
| Python 3.12 + uv | The language, and the tool that installs packages and runs commands |
| FastAPI + Uvicorn | The web server and JSON API, including the streaming endpoints |
| Server-Sent Events | One-way live updates to the browser: indexing progress and answer text |
| Jinja2 + plain JavaScript | Server-rendered pages with a small script; no frontend framework |
| PostgreSQL 16 | Stores repos, files, chunks, jobs and query logs; also the job queue |
| pgvector (HNSW index) | Fast nearest-neighbour search over the embedding vectors |
| Postgres full-text search | The keyword half of hybrid search |
| psycopg 3 | The Python driver, with a connection pool |
| tree-sitter | Parses source code so chunks follow functions and classes |
| Google Gemini (`google-genai` SDK) | `gemini-3.1-flash-lite` answers and runs the agent; `gemini-embedding-2` makes vectors |
| Anthropic Claude (optional) | Alternative answer model, chosen with `LLM_PROVIDER=anthropic` |
| Voyage AI (optional) | Alternative code embeddings and a reranker |
| Typer + Rich | The `repolens` command-line tool |
| pytest + ruff | Tests (with fake models, so no API costs) and linting |
| Docker + docker compose | Runs Postgres locally, and packages the app as an image |
| GitHub Actions | Runs lint, tests and a Docker build on every push |

### Why Gemini Flash-Lite

You asked for one of the cheaper models. `gemini-3.1-flash-lite` is Google's lowest-cost current model that supports tool calling and structured output, which the agent and the eval judge need. It costs $0.25 per million input tokens and $1.50 per million output tokens, and it has a free tier. A typical RAG question sends about 10,000 tokens and gets about 500 back, so it costs well under a cent.

`gemini-2.5-flash-lite` is cheaper ($0.10 / $0.40), but Google now offers it only to accounts that used 2.5 models before, so it isn't the default. You can still set `LLM_MODEL=gemini-2.5-flash-lite` if your account has it.

The trade-off: a small model writes less thorough answers and is weaker at long agent investigations than a large one. The code is the same for any model, so switching is one setting.

## Every file, explained

All application code lives in `src/repolens/`. Paths below are relative to that folder unless they start at the repo root.

### Project root

| File | What it is |
| --- | --- |
| `README.md` | The project's front page: what it does, setup, settings, design decisions |
| `docs/HOW_IT_WORKS.md` | A long beginner-friendly walkthrough, with a file-by-file table |
| `BUILD_PLAN.md` | The milestone plan (M0–M11) the project was built from |
| `pyproject.toml` / `uv.lock` | Dependencies and tool settings; the lock file pins exact versions |
| `.env.example` | Template for settings and API keys; copy it to `.env` (never committed) |
| `Makefile` | Shortcuts: `make setup`, `make db-up`, `make dev`, `make worker`, `make test` |
| `Dockerfile` / `.dockerignore` | Builds the app image (Python 3.12 slim, runs as a non-root user) |
| `docker-compose.yml` | Postgres by default; adds web and worker with `--profile app` |
| `.github/workflows/ci.yml` | GitHub Actions: lint, tests against a real Postgres, Docker build |
| `scripts/check_datasets.py` | Checks every expected answer location in the eval datasets |

### Core

| File | What it does |
| --- | --- |
| `config.py` | Every setting in one typed object, read from environment variables |
| `models.py` | Shared data types: chunks, search hits, citations, answers, token usage |
| `cli.py` | The `repolens` command: `db init`, `index`, `repos`, `search`, `ask`, `eval`, `eval-calibrate`, `worker` |
| `worker.py` | The background indexer: claims queued jobs and runs the pipeline |

### `db/` – database

| File | What it does |
| --- | --- |
| `schema.sql` | Tables (repos, files, chunks, index_jobs, query_logs) and their indexes |
| `connection.py` | Connection pool; `init_db` creates tables, `--reset` recreates them |
| `queries.py` | The SQL used by the rest of the app, in one place |

### `ingest/` – indexing

| File | What it does |
| --- | --- |
| `github.py` | Validates GitHub URLs, looks up the repo and commit, makes the shallow clone |
| `file_filter.py` | Decides which files to skip (vendored, generated, binary, secrets, huge) |
| `languages.py` | Per-language tree-sitter rules: which syntax nodes are functions and classes |
| `ast_chunker.py` | Cuts code into function, method and class chunks |
| `fixed_chunker.py` | The fallback: 60-line windows, Markdown by heading; also token estimates |
| `repo_map.py` | Builds the short repo overview given to the model |
| `pipeline.py` | Runs the whole indexing flow and writes everything in one transaction |

### `embeddings/` – text to vectors

| File | What it does |
| --- | --- |
| `base.py` | The interface every embedder follows |
| `gemini.py` | Default: Gemini `gemini-embedding-2`, 768 dimensions, query and document prefixes |
| `voyage.py` | Optional Voyage AI embedder; also the shared batching helper |
| `local.py` | Optional open-source model that runs on your machine |
| `fake.py` | Deterministic vectors for tests |

### `retrieval/` – search

| File | What it does |
| --- | --- |
| `vector_search.py` | Meaning-based search with pgvector |
| `keyword_search.py` | Exact-word search with Postgres full-text search |
| `tokenize.py` | Splits identifiers like `getUserName` into words for keyword search |
| `fusion.py` | Reciprocal Rank Fusion |
| `reranker.py` | Optional reranking (Voyage, local, none or fake) |
| `strategies.py` | The named recipes: `baseline`, `ast`, `hybrid`, `hybrid_rerank` |
| `retriever.py` | Runs a strategy end to end and returns the top chunks |

### `generation/` – writing answers

| File | What it does |
| --- | --- |
| `llm.py` | The LLM interface, `get_llm()` (picks the provider), and the Claude client |
| `gemini_llm.py` | The default Gemini client: tools, thought signatures, thinking levels, usage |
| `prompts.py` | The system prompts for RAG, the agent and the judge |
| `context_builder.py` | Formats chunks with line numbers within a token budget |
| `citations.py` | Finds `[path:start-end]` citations, validates them and builds GitHub links |
| `answerer.py` | RAG mode from start to finish |

### `agent/` – agent mode

| File | What it does |
| --- | --- |
| `tools.py` | The five read-only tools, their schemas, size limits and path checks |
| `runner.py` | The tool loop with step and token budgets, evidence tracking and logging |

### `web/` – the website and API

| File | What it does |
| --- | --- |
| `app.py` | Creates the FastAPI app; security headers and request IDs |
| `api.py` | JSON endpoints: submit a repo, progress events, ask, stats, health check |
| `pages.py` | The HTML pages: home, repo page, stats |
| `sse.py` | Turns answer and progress events into a Server-Sent Events stream |
| `rate_limit.py` | Per-visitor limits, hashed IPs and the daily budget guard |
| `schemas.py` | Request and response shapes, with validation |
| `templates/*.html` | Page layouts (Jinja2) |
| `static/app.js`, `static/app.css` | The browser script (streaming, progress) and styles |

### `evals/` and `observability/`

| File | What it does |
| --- | --- |
| `evals/dataset.py` | Loads and validates the question YAML files |
| `evals/metrics.py` | Recall@k, MRR and the other scores |
| `evals/judge.py` | Has the judge model grade answers against reference answers |
| `evals/runner.py` | Runs the eval with caching and cost estimates |
| `evals/report.py` | Writes `report.md` and `results.json` |
| `observability/costs.py` | Price table and token-to-dollar math (Gemini, Claude, Voyage) |
| `observability/timing.py` | Times each stage (embed, search, LLM, tools) |
| `observability/query_log.py` | Saves each question's details to `query_logs` |

### `tests/`

153 tests. Unit tests cover single pieces with no database; integration tests run against a real Postgres. `fakes.py` replaces the LLM, and the settings use fake embedders and rerankers, so the tests never call a paid API. `test_gemini.py` checks the Gemini translation layer with a stub in place of the network. `test_security.py` covers path escapes, runaway regexes and a planted prompt-injection file.

## How to run it

### 1. Get a Gemini API key

Create a key at Google AI Studio (aistudio.google.com/apikey). The free tier is enough to try RepoLens.

### 2. Put the key in `.env`, not in a chat

In the project folder, copy the template and add the key with your own editor:

```bash
cd ~/repolens
cp .env.example .env
open -e .env        # set GEMINI_API_KEY=your-key and save
```

`.env` is listed in `.gitignore`, so the key never goes to GitHub. Don't paste the key into chats, issues or commits. If it leaks, delete it in AI Studio and create a new one.

### 3. Start the database and the app

```bash
make setup          # install dependencies
make db-up          # start PostgreSQL + pgvector in Docker
make db-init        # create the tables (768-dimension vectors)
make worker         # terminal 1: the background indexer
make dev            # terminal 2: the website at http://localhost:8000
```

Open `http://localhost:8000`, paste a public GitHub URL such as `https://github.com/psf/requests`, and ask a question when indexing finishes.

### 4. Or use the command line

```bash
uv run repolens index https://github.com/psf/requests
uv run repolens ask psf/requests "How are redirects followed?"
uv run repolens ask psf/requests "Trace requests.get to the socket" --mode agent
uv run repolens eval --retrieval-only     # search quality only, no LLM calls
```

### 5. Or run everything in Docker

```bash
docker compose --profile app up --build   # postgres + web + worker
```

### Switching models later

| To use | Set in `.env` |
| --- | --- |
| Claude instead of Gemini | `LLM_PROVIDER=anthropic`, `LLM_MODEL=claude-haiku-5-5`, `JUDGE_MODEL=claude-haiku-5-5`, `ANTHROPIC_API_KEY=...` |
| A different Gemini model | `LLM_MODEL=gemini-3.5-flash-lite` (or any other Gemini model) |
| A reranker | `RERANK_PROVIDER=voyage`, `VOYAGE_API_KEY=...`, `DEFAULT_STRATEGY=hybrid_rerank` |
| A different vector size | `EMBEDDING_DIM=...`, then `uv run repolens db init --reset` and index again |

`db init --reset` deletes all indexed repos. If the database and `EMBEDDING_DIM` disagree, `db init` says so instead of failing later.
