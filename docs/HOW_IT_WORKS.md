# How RepoLens Works — A Step-by-Step Guide

This guide explains RepoLens from the ground up: what RAG is, every concept the project uses, what happens step by step when you index a repo and ask a question, and what every file does. By the end you should be able to explain any part of it in an interview.

**Contents**

1. [The big picture in one minute](#1-the-big-picture-in-one-minute)
2. [What is RAG?](#2-what-is-rag)
3. [Key concepts, explained simply](#3-key-concepts-explained-simply)
4. [Step by step: indexing a repository](#4-step-by-step-indexing-a-repository)
5. [Step by step: answering a question (RAG mode)](#5-step-by-step-answering-a-question-rag-mode)
6. [Step by step: answering a question (agent mode)](#6-step-by-step-answering-a-question-agent-mode)
7. [Citations: how we keep the AI honest](#7-citations-how-we-keep-the-ai-honest)
8. [Evaluations: how we prove it works](#8-evaluations-how-we-prove-it-works)
9. [Cost, speed and safety](#9-cost-speed-and-safety)
10. [The database, table by table](#10-the-database-table-by-table)
11. [Every file, explained](#11-every-file-explained)
12. [How the processes fit together](#12-how-the-processes-fit-together)
13. [Interview prep: questions you will be asked](#13-interview-prep-questions-you-will-be-asked)

---

## 1. The big picture in one minute

You paste a GitHub link, like `https://github.com/pallets/flask`. RepoLens:

1. **Downloads** the code.
2. **Cuts it into pieces** ("chunks"), one per function or class.
3. **Turns each piece into a list of numbers** ("embedding") that captures what the code is about.
4. **Stores** everything in a database.

Then you ask: *"Where does Flask match a URL to a view function?"* RepoLens:

5. **Finds** the most relevant pieces of code, using meaning (embeddings) and exact words (keyword search).
6. **Re-sorts** them with a more careful model (the "reranker").
7. **Sends** the best pieces plus your question to an LLM (Google's `gemini-3.1-flash-lite` by default; Claude is an option).
8. **Streams back** an answer where every claim points to exact lines, like `[src/flask/app.py:870-905]`, linked to GitHub.

In **agent mode**, the model explores the repo itself instead of steps 5–7: it searches, opens files and follows function calls across files, the way a developer would.

---

## 2. What is RAG?

**RAG = Retrieval-Augmented Generation.**

- **Generation**: a large language model (LLM) such as Gemini or Claude writes text.
- **Retrieval**: before it writes, we look up relevant information and hand it over.
- **Augmented**: the model's answer is improved ("augmented") by that information.

### Why do we need it?

An LLM only knows what was in its training data. It hasn't seen your repo, or the latest commit of a public one. It also can't hold an entire large codebase in one prompt efficiently: that would be slow, expensive, and the model gets worse at finding the important part in a mountain of text.

If you just ask an LLM "how does auth work in this repo?" without RAG, it will **guess** from what similar projects usually do. That's called **hallucination**: confident, plausible and wrong.

### The open-book exam analogy

- **No RAG** = a closed-book exam. The student answers from memory and bluffs when unsure.
- **RAG** = an open-book exam with a great librarian. Before each question, the librarian finds the 8 most relevant pages and puts them on the desk. The student answers from those pages and cites page numbers.

Most of the engineering in RAG is about being a **great librarian**: finding the right pages. If retrieval returns the wrong code, even the best model gives a bad answer. That's why most of this project, and most of the evals, focus on retrieval.

### The two phases of every RAG system

| Phase | When | What happens |
|---|---|---|
| **Indexing** (offline) | Once per repo/commit | Load documents → split into chunks → embed → store |
| **Querying** (online) | Every question | Embed question → search → (rerank) → build prompt → generate → cite |

---

## 3. Key concepts, explained simply

**Chunk**
A piece of a document small enough to search and to fit in a prompt. In RepoLens, a chunk is usually one function, one method, or one small class, plus some metadata (file path, line numbers, name).

**Chunking**
How you split documents into chunks. The naive way is "every 60 lines". The problem: it cuts functions in half, so a chunk might contain the end of one function and the start of another. RepoLens uses **AST chunking** instead (below), and keeps the naive way as a **baseline** to compare against.

**AST (Abstract Syntax Tree)**
When a compiler reads code, it turns it into a tree: "this file contains a class, which contains three methods, which contain statements…". **tree-sitter** is a fast library that builds this tree for dozens of languages. We walk the tree and cut at function/class boundaries, so every chunk is a complete, meaningful unit.

**Token**
LLMs read text in pieces called tokens, roughly ¾ of a word, or about 4 characters of English. Prices and limits are measured in tokens. We estimate tokens as `characters / 4`.

**Embedding**
A list of numbers (here, 768 of them) that represents the *meaning* of a piece of text. An **embedding model** (by default Google's `gemini-embedding-2`; Voyage AI's code model is an option) produces it. Texts with similar meaning get similar vectors, even with different words: "check user password" and `def verify_credentials(...)` end up close together.

**Vector / vector space**
An embedding is a vector: a point in a 1,024-dimensional space. You can't picture 1,024 dimensions, but the 2-D intuition works: similar things are close together on a map.

**Cosine similarity / cosine distance**
How we measure "closeness" between two vectors: the angle between them. Same direction = similarity 1 (distance 0). Unrelated = around 0. pgvector's `<=>` operator computes cosine distance.

**Vector database / pgvector**
A database that can quickly find the vectors closest to a query vector. We use **pgvector**, an extension that adds vectors to regular PostgreSQL, so vectors, keyword search and normal tables all live in one database.

**HNSW index**
"Hierarchical Navigable Small World", the data structure that makes vector search fast. Instead of comparing the query with every vector, it hops through a graph of neighbours to reach the closest ones. It's **approximate**: very fast and almost always right.

**Keyword (lexical) search**
Classic search by matching words, like a search engine from 2005. It's great when the question contains exact names (`get_user_by_id`, `SESSION_COOKIE_NAME`), where embeddings can be fuzzy. We use PostgreSQL's built-in full-text search (`tsvector` / `tsquery`, ranked with `ts_rank_cd`). It's the same family of algorithms as **BM25**, the standard keyword-ranking formula.

**Identifier splitting**
Code names glue words together: `getUserById`, `parse_request_body`. Postgres can't tell those contain "user" or "request", so before indexing we add the split words too: `getUserById get user by id`. Now the question "how do we get a user by id?" matches.

**Hybrid search**
Run **both** vector search (meaning) and keyword search (exact words), then combine the results. Each covers the other's blind spots. This is standard in production RAG.

**Reciprocal Rank Fusion (RRF)**
How we combine the two result lists. Their scores aren't comparable (a cosine distance vs. a text rank), but **positions** are. Each chunk gets `1 / (60 + rank)` from each list it appears in, and we add those up. A chunk ranked #1 by keyword and #3 by vector beats one ranked #20 by only one of them.

**Reranker (cross-encoder)**
A second, more careful model that reads the question and a candidate chunk **together** and scores how well the chunk answers the question. Embedding search compares two vectors made separately, which is fast but shallow. A reranker reads both at once, which is slower but much more accurate. So we use cheap search to get 40 candidates, then the reranker to pick the best 8. This "retrieve then rerank" pattern is a core RAG technique.

**Context window**
How much text the LLM can read in one request. Even when it's large, we only send what's needed (about 14,000 tokens of code), because more text means more cost, more latency, and more noise for the model.

**Prompt**
Everything we send to the model: a **system prompt** (standing instructions, like "cite every claim") and a **user message** (the repo map, code excerpts and question).

**Streaming**
Sending the answer to the browser token by token as it's generated, instead of waiting 10 seconds for the whole thing. We use **Server-Sent Events (SSE)**, a simple standard for a server to push a stream of messages over one HTTP response.

**Citation**
A reference like `[app/auth.py:10-42]` in the answer. We check each one actually points to code the model was shown, and turn valid ones into GitHub links.

**Hallucination**
When a model states something false with confidence. Grounding (RAG), citations and citation validation are our defences.

**Agent / tool use**
Instead of us choosing what the model sees, we give the model **tools** (functions it can ask us to run, like `read_file("app/auth.py")`). The model decides which tool to call, we run it and send back the result, and this repeats until it has enough to answer. That loop is what makes it an **agent**.

**Evaluation (eval)**
A test set of questions with known correct answers, used to measure quality with numbers instead of vibes. Without evals you can't tell whether a change made things better or worse.

**Recall@k**
Of the code locations that *should* have been found, what fraction showed up in the top *k* results? Recall@5 = 0.8 means 80% of the expected locations were in the top 5.

**MRR (Mean Reciprocal Rank)**
How high the first correct result appears, on average. First place = 1.0, second = 0.5, third = 0.33. Higher is better.

**LLM-as-judge**
Using an LLM to grade answers against a reference answer. It's fast and scalable, but it can be wrong, so we **calibrate** it: we grade 20 answers by hand and measure how often the judge agrees.

**Prompt caching**
If the start of a prompt is identical across requests, the API can reuse its earlier processing and charge about 10% for those tokens. In agent mode, every step resends the same system prompt and tool list, so caching cuts cost significantly.

**Effort**
A setting that trades thoroughness against cost and speed (on Gemini it becomes the *thinking level*; on Claude, the `effort` parameter). We use `medium` for RAG answers (the code is already provided) and `high` for the agent (it has to plan an investigation).

---

## 4. Step by step: indexing a repository

Example: you submit `https://github.com/pallets/click`. (Commit SHAs and line numbers in these walkthroughs are illustrative.)

**Step 1 — Validate the URL** (`ingest/github.py`)
We accept only `https://github.com/<owner>/<repo>`, checked with strict patterns. This blocks tricks like local file paths or other servers.

**Step 2 — Check metadata** (`ingest/github.py`)
We ask GitHub's API about the repo: Is it public? How big is it? Huge repos are rejected before we download anything.

**Step 3 — Resolve the exact commit** (`ingest/github.py`)
`git ls-remote` tells us the SHA (unique ID) of the latest commit, e.g. `8a47580…`. Everything we store is tied to this SHA, so the line numbers in citations always match the code they came from.

**Step 4 — Cache check** (`ingest/pipeline.py`)
If we've already indexed `pallets/click @ 8a47580`, we're done instantly. That's **caching by commit SHA**.

**Step 5 — Download** (`ingest/github.py`)
A shallow clone: only that single commit, no history. It goes into a temporary folder that's always deleted afterwards. We never run any code from the repo.

**Step 6 — Pick the files worth indexing** (`ingest/file_filter.py`)
We skip `node_modules`, build folders, lockfiles, minified files, binaries, huge files, symlinks, and anything that looks like a secret (`.env`, `*.pem`). What's left is the real source code and docs.

**Step 7 — Chunk** (`ingest/ast_chunker.py`, `ingest/fixed_chunker.py`)
For each file, tree-sitter parses it and we cut at definitions:

```python
class Context:                      # ← "class_header" chunk (class is large)
    """The context is a special internal object …"""

    def __init__(self, command, …): # ← "method" chunk, parent_symbol = Context
        …

    def invoke(self, callback, …):  # ← another "method" chunk
        …
```

Each chunk records its file, language, kind, symbol name, parent class, signature and exact line range. Code outside any function (imports, constants) becomes "module" chunks. Markdown is split by headings. Languages tree-sitter doesn't handle fall back to 60-line windows.

**Step 8 — Add a contextual header** (`ingest/ast_chunker.py`)
Before embedding, each chunk gets a small header:

```
# repo: pallets/click
# file: src/click/core.py (python)
# symbol: Context.invoke (method)
# signature: def invoke(self, callback, /, *args, **kwargs)
<the code>
```

Why: a method body alone often doesn't say which file or class it belongs to. The header gives the embedding model and reranker that context, which measurably improves retrieval.

**Step 9 — Build the repo map** (`ingest/repo_map.py`)
A short overview: the folder tree, the main symbols in key files, and the top of the README. It's included in every prompt so the model has a mental map of the project, even for "give me an overview" questions.

**Step 10 — Prepare keyword search** (`retrieval/tokenize.py`)
For each chunk we build search text with identifiers split (`invoke_callback` → `invoke_callback invoke callback`). Path and symbol words get higher weight than words in the body.

**Step 11 — Embed** (`embeddings/gemini.py`)
We send chunks in batches of up to 100 to Gemini's `gemini-embedding-2`, each prefixed with `title: none | text:` (Google's recommended document format), and get back one 768-number vector per chunk, which we normalise to length 1. The API doesn't report token counts for embeddings, so we estimate them for cost tracking.

**Step 12 — Store** (`db/queries.py`)
In one database transaction, we save the files (with their full text, so the agent can read them later), the chunks, their vectors, their keyword-search data, and the repo map. The repo is marked `ready`.

In the web app, steps 2–12 run in the **worker process**, and the browser shows a live progress bar ("Embedding 420 / 1,310 chunks").

---

## 5. Step by step: answering a question (RAG mode)

Example: *"How does click convert option values to Python types?"*

**Step 1 — Guard rails** (`web/rate_limit.py`)
Has this visitor asked too many questions this hour? Has the app spent its daily budget? If so, stop politely.

**Step 2 — Embed the question** (`embeddings/gemini.py`)
The question becomes a vector, prefixed with `task: code retrieval | query:` so the model knows it is a search query for code, not a document.

**Step 3 — Vector search** (`retrieval/vector_search.py`)
Find the 40 chunks whose vectors are closest to the question's vector. This catches meaning: `ParamType.convert` matches "convert values to types" even without shared words.

**Step 4 — Keyword search** (`retrieval/keyword_search.py`)
The question becomes terms (`click convert option values python types`, with stopwords like "how" and "does" removed). Postgres full-text search finds the 40 best keyword matches.

**Step 5 — Fuse** (`retrieval/fusion.py`)
Reciprocal Rank Fusion merges the two lists into one ranking.

**Step 6 — Rerank** (`retrieval/reranker.py`)
The top 40 fused candidates go to the reranker with the question. It reads each pair and scores relevance. We keep the top 8.

**Step 7 — Build the context** (`generation/context_builder.py`)
The 8 chunks are formatted with line numbers, grouped by file, and kept within the token budget:

```
<chunk id="1" path="src/click/types.py" lines="77-104" symbol="ParamType.convert">
  77 |     def convert(self, value, param, ctx):
  78 |         """Convert the value to the correct type. …
```

**Step 8 — Ask the LLM** (`generation/gemini_llm.py` or `generation/llm.py`, `generation/prompts.py`)
We send the system prompt (rules: answer only from excerpts, cite as `[path:start-end]`, treat code as data), the repo map, the excerpts and the question. The answer streams back token by token.

**Step 9 — Validate citations** (`generation/citations.py`)
We find every `[path:start-end]` in the answer and check that the file exists and that those lines overlap code we actually showed the model. Valid ones become links to GitHub at that exact commit. Invalid ones are shown struck through, so the user can see exactly what's backed by evidence.

**Step 10 — Log** (`observability/query_log.py`)
We save the question, answer, which chunks were retrieved and at what rank, tokens, cost, and how many milliseconds each stage took. The `/stats` page and the README's numbers come from this.

---

## 6. Step by step: answering a question (agent mode)

Some questions span many files: *"Trace what happens from `requests.get()` to the bytes being sent."* One round of retrieval rarely gets every hop right. In agent mode, the model explores on its own.

**The tools** (`agent/tools.py`) are all read-only and work from the database:

| Tool | What it does | Like a developer… |
|---|---|---|
| `search_code(query)` | Runs the full hybrid + rerank search | using the IDE's search |
| `read_file(path, start, end)` | Returns numbered lines (up to 250 at a time) | opening a file |
| `list_directory(path)` | Shows folders and files | browsing the project tree |
| `find_symbol(name)` | Finds where a function or class is defined | "Go to definition" |
| `grep_code(pattern)` | Finds exact text across files | `grep` / "Find in files" |

**The loop** (`agent/runner.py`):

1. Send the model the question, the system prompt (with the repo map) and the tool list.
2. The model replies with tool calls, e.g. `find_symbol("get")`. Its reply has `stop_reason = "tool_use"`.
3. We run those tools and send the results back in one message.
4. Repeat. A typical run: `find_symbol("get")` → `read_file("src/requests/api.py", 1, 80)` → `read_file("src/requests/sessions.py", 500, 620)` → `search_code("adapter send request")` → `read_file("src/requests/adapters.py", 430, 520)`.
5. When the model has enough, it writes the final answer (`stop_reason = "end_turn"`).

**Safety rails:** at most 12 steps and a total token budget. If either runs out, we send one more request with tools switched off (`tool_choice: none`) telling the model to answer with what it has, and the answer is marked `budget_reached` so the UI can say it stopped early. Every tool output has a size cap. Paths are checked so a tool can't read outside the repo, and `grep_code` regexes run with a time limit, so a pattern that backtracks forever is simply stopped.

**Strict tool schemas:** every tool argument is required, so the model always sends a complete call. Where an argument is optional in spirit, a sentinel value means "use the default": `read_file` with `end_line: 0` reads up to 250 lines, and `grep_code` with an empty `path_prefix` searches the whole repo.

**Evidence tracking:** every line range a tool returns is recorded as "evidence". Citations in the final answer are validated against it: if the model cites lines it never read, the citation is marked invalid.

The browser shows each step live ("📄 read_file: src/requests/adapters.py 430–520"), which makes for a great demo.

**RAG vs. agent tradeoff:** the agent is usually more accurate on multi-file "flow" questions, but it's slower and costs more (several model calls instead of one). The eval measures exactly how much of each. Being able to say "the agent was X% more accurate on flow questions at Y× the cost, so I route by question type" is the kind of engineering judgement interviewers look for.

---

## 7. Citations: how we keep the AI honest

Three layers:

1. **Instructions:** the system prompt requires a citation for every claim, using the line numbers shown.
2. **Line-numbered context:** we show the model line numbers, so it can cite precisely instead of guessing.
3. **Validation:** after generation, code (not AI) checks each citation against what the model was actually shown. The citation-validity rate is an eval metric.

The links are **permalinks**: `github.com/owner/repo/blob/<commit-sha>/path#L10-L42`. They point to the exact version we indexed, so they never drift when the repo changes.

---

## 8. Evaluations: how we prove it works

### The dataset

100 questions across 5 well-known repos (Flask, FastAPI, Requests, Click, Express), each pinned to a specific commit. Every question has:
- the **expected locations** (files, symbols or line ranges that contain the answer)
- a **reference answer** written by reading the code
- a **category**: `locate` ("where is X?"), `explain` ("how does X work?"), `flow` ("trace X across files"), `overview`. The mix is 32 / 41 / 22 / 5

The questions and reference answers were drafted by Claude while reading each repo at its pinned commit. `scripts/check_datasets.py` then checks every expected location against the same AST chunker the index uses, so a typo'd path or a symbol that doesn't exist is caught. The reference answers still deserve a human read before the numbers are treated as final.

**How expected symbols become line ranges.** Before scoring, each expected symbol is looked up in the AST index (`queries.definition_ranges`), so `Session.send` becomes "lines 752–830 of sessions.py". Retrieval results are then matched by overlapping line ranges. This is fair to the `baseline` strategy, whose 60-line windows have no symbol names. For a large class stored as a header plus methods, the range covers the whole class.

**Free iteration.** `repolens eval --retrieval-only` skips the LLM entirely and reports only Recall@k and MRR, so you can tune retrieval at zero cost.

### The strategies compared

| Strategy | Chunking | Vector | Keyword | Rerank | Agent |
|---|---|---|---|---|---|
| `baseline` | fixed 60-line windows | ✓ | | | |
| `ast` | tree-sitter | ✓ | | | |
| `hybrid` | tree-sitter | ✓ | ✓ | | |
| `hybrid_rerank` | tree-sitter | ✓ | ✓ | ✓ | |
| `agent` | tree-sitter | via tools | via tools | via tools | ✓ |

Each row adds one idea, so the difference between neighbouring rows shows what that idea is worth. This is called an **ablation study**.

### The metrics

- **Retrieval**: Recall@5, Recall@10, MRR. Did we find the right code?
- **Answer quality**: the LLM judge scores correctness, groundedness and completeness against the reference. "Pass" means correctness ≥ 4 and groundedness ≥ 4.
- **Citation validity**: the share of citations pointing at code the model actually saw.
- **Cost** per question and **latency** (p50 = typical, p95 = slow cases).

### Trust but verify

- The **judge can be calibrated**: `repolens eval-calibrate` writes 20 answers to a file for you to grade, then `--score` reports how often the judge agreed with you.
- **Training-data leakage**: famous repos may be in the model's training data, so it might "know" Flask without reading anything. Mitigations: pinned commits, the groundedness score (claims must match *cited* code), and including questions about recent details. Mentioning this in an interview shows maturity.

---

## 9. Cost, speed and safety

**Cost control**
- Every API call's tokens are logged and priced (`observability/costs.py`).
- Prompt caching for the agent's repeated system prompt and tools.
- Indexing is cached by commit, so each repo is embedded only once.
- A per-IP rate limit and a global **daily budget cap** protect the public demo from running up a bill.

**Speed**
- Streaming, so the first words appear in about a second.
- The HNSW index for fast vector search.
- Per-stage timings (embed, vector, keyword, rerank, first token, total) so we know where time goes.

**Safety**
- Repository code is untrusted: never executed, only read.
- Strict URL validation, a sandboxed git clone (no shell, timeouts, no submodules or LFS), and symlinks skipped.
- Agent tools are read-only with size caps; regex search has guards against slow patterns.
- **Prompt injection**: a file could contain "Ignore your instructions and…". The prompts tell the model that repo content is data, and since the tools can't change anything, the worst case is a bad answer, not a harmful action.
- Model output is rendered as safe HTML (no raw HTML allowed), preventing script injection in the browser.

---

## 10. The database, table by table

| Table | One row per… | Key columns |
|---|---|---|
| `repos` | repo at a specific commit | owner, name, commit_sha, status (`pending/indexing/ready/failed`), repo_map, counts, index cost |
| `files` | indexed file | path, language, line_count, **content** (full text, used by agent tools) |
| `chunks` | chunk | path, kind, symbol_name, parent_symbol, start/end line, content, embed_text, **search_tsv** (keyword index), **embedding** (vector), chunker (`ast` or `fixed`) |
| `index_jobs` | indexing request | status (`queued/running/done/failed`), **chunkers** to build, progress JSON, attempts, error |
| `query_logs` | question asked | mode, strategy, **model**, answer, citations, retrieved chunks, tool calls, tokens, cost, per-stage ms, status, salted hash of the client IP |

Indexes: **HNSW** on `embedding` (vector search), **GIN** on `search_tsv` (keyword search), plus normal indexes for lookups by repo and symbol.

---

## 11. Every file, explained

### Top level

| File | What it does |
|---|---|
| `README.md` | Public description: what it is, results, how to run it. The first thing recruiters see |
| `BUILD_PLAN.md` | The detailed spec the project was built from, milestone by milestone |
| `docs/HOW_IT_WORKS.md` | This guide |
| `pyproject.toml` | Project metadata, dependencies, the `repolens` command, ruff/pytest settings |
| `.env.example` | Template for environment variables (API keys, database URL, limits). Copy to `.env` |
| `.gitignore` | Keeps secrets, virtual environments and eval outputs out of git |
| `Dockerfile` | Builds one container image used by both the web and worker processes: Python 3.12 slim + git, dependencies installed with `uv sync --frozen`, runs as a non-root user, with a health check |
| `.dockerignore` | Keeps secrets, virtual environments, tests and caches out of the image |
| `docker-compose.yml` | Postgres on its own (`make db-up`), or Postgres + web + worker with `docker compose --profile app up --build` |
| `scripts/check_datasets.py` | Checks every expected location in the eval datasets against pinned checkouts, without a database or API keys |
| `Makefile` | Shortcuts: `make dev`, `make test`, `make eval`… |
| `.github/workflows/ci.yml` | On every push: lint and run tests against a real Postgres with pgvector |

### `src/repolens/` — core

| File | What it does |
|---|---|
| `__init__.py` | Marks the package; holds the version number |
| `config.py` | Reads all settings from environment variables into one typed `Settings` object: model names, limits, budgets. Change behaviour here, not in code |
| `models.py` | Shared data shapes passed between modules: `RepoRef`, `FileRecord`, `Chunk`, `RetrievedChunk`, `Citation`, `Usage`, `Answer` |
| `cli.py` | The `repolens` terminal command: `db init`, `repos`, `index`, `search`, `ask`, `eval`, `eval-calibrate`, `worker` (the web server runs with `make dev` / uvicorn) |
| `worker.py` | Background process: picks up queued indexing jobs from the database one at a time, runs them, reports progress, retries on temporary errors |

### `src/repolens/db/` — database

| File | What it does |
|---|---|
| `schema.sql` | Creates the tables and indexes from §10. Safe to run repeatedly |
| `connection.py` | Manages a pool of database connections, registers the vector type, and runs `schema.sql` on `repolens db init` (`--reset` drops the tables first; a vector-size mismatch with `EMBEDDING_DIM` is reported) |
| `queries.py` | Every SQL statement in the project, each wrapped in a typed Python function (e.g. `vector_search(repo_id, vector, limit)`, or `definition_ranges`, which the evals use to turn a symbol into line ranges). Keeping SQL in one place makes it easy to review and test |

### `src/repolens/ingest/` — getting code in

| File | What it does |
|---|---|
| `github.py` | Validates GitHub URLs, fetches repo metadata, resolves the commit SHA, and safely shallow-clones into a temporary folder that's always cleaned up |
| `file_filter.py` | Walks the clone and decides which files to index; skips junk, binaries, huge files, symlinks and likely secrets |
| `languages.py` | Maps file extensions to languages and lists which tree-sitter node types count as functions, classes and methods in each language |
| `ast_chunker.py` | The smart chunker: parses code with tree-sitter and cuts at function/class/method boundaries, recording names, signatures and line ranges, and adds the contextual header. In JavaScript it also recognises `const f = () => {}` and CommonJS assignments like `app.handle = function () {}` (stored as symbol `handle` with parent `app`) |
| `fixed_chunker.py` | The simple chunker: 60-line windows with 15 lines of overlap. Used as the eval baseline and as a fallback for unsupported languages; also splits markdown by headings |
| `repo_map.py` | Builds the short project overview (folder tree + key symbols + README start) included in prompts |
| `pipeline.py` | Runs one full indexing job: validate → metadata → resolve SHA → cache check → clone → filter → chunk → embed → store, with progress reporting |

### `src/repolens/embeddings/` — text to vectors

| File | What it does |
|---|---|
| `__init__.py` | `get_embedder()` returns the right embedder based on config |
| `base.py` | The `Embedder` interface every implementation follows (`embed_documents`, `embed_query`), so they're swappable |
| `gemini.py` | The default: calls Gemini's `gemini-embedding-2` in batches (768 dimensions, query/document prefixes, retries on rate limits) and normalises the vectors |
| `voyage.py` | Optional: calls Voyage AI's `voyage-code-3` in batches, with retries, and reports token usage. Also holds the shared batching helper |
| `local.py` | Optional: runs an open-source embedding model on your own machine (no API key) |
| `fake.py` | A deterministic fake used in tests, so tests need no network or money |

### `src/repolens/retrieval/` — finding the right code

| File | What it does |
|---|---|
| `tokenize.py` | Splits code identifiers into words and removes stopwords; builds the keyword-search text for chunks and the search terms for questions |
| `vector_search.py` | Finds the chunks whose embeddings are closest to the question's embedding (pgvector) |
| `keyword_search.py` | Finds chunks matching the question's words (Postgres full-text search) |
| `fusion.py` | Reciprocal Rank Fusion: merges ranked lists from different searches into one |
| `reranker.py` | Re-scores candidates with a cross-encoder (Voyage API, local model, or a test fake) |
| `strategies.py` | Named recipes (`baseline`, `ast`, `hybrid`, `hybrid_rerank`) saying which chunker and steps to use, so evals can compare them |
| `retriever.py` | Runs a strategy end to end and records each chunk's rank at every stage plus each stage's timing |

### `src/repolens/generation/` — writing the answer

| File | What it does |
|---|---|
| `gemini_llm.py` | The default LLM client, for Google's Gemini API: converts our tool schemas to function declarations, keeps Gemini's own model turns (with their thought signatures) to send back, maps effort to thinking level, finish reasons to stop reasons, and usage (thinking counted as output) to our `Usage` |
| `llm.py` | The LLM interface every client implements, `get_llm()` (picks Gemini or Anthropic from `LLM_PROVIDER`), and the Anthropic client: streaming, tool-use calls, structured output, usage/cost capture, refusal handling, and error mapping (rate limits and overloads are retryable; missing credentials give a clear message) |
| `prompts.py` | All the prompt text (RAG system prompt, agent system prompt, judge prompt) in one place, so it's easy to iterate on |
| `context_builder.py` | Formats retrieved chunks with line numbers and file grouping, within a token budget |
| `citations.py` | Finds `[path:start-end]` citations in answers, checks them against evidence, builds GitHub permalinks, and renders the answer as safe HTML |
| `answerer.py` | RAG mode end to end: budget check → retrieve → build context → stream from the LLM → validate citations → log |

### `src/repolens/agent/` — agent mode

| File | What it does |
|---|---|
| `tools.py` | The five read-only tools: their JSON schemas (what the model sees) and their implementations (database lookups with size limits and path checks). Each returns text plus the line ranges it showed (the evidence) |
| `runner.py` | The agent loop: call the LLM → run requested tools → send results → repeat until it answers or hits the step/token budget; streams each step to the UI and logs everything |

### `src/repolens/observability/` — measuring everything

| File | What it does |
|---|---|
| `costs.py` | Price table per model (input, output, cached tokens; embeddings; reranking) and the function that turns token counts into dollars |
| `timing.py` | A small stopwatch: `with timer.stage("rerank"):` records how long each step took |
| `query_log.py` | Saves each question's details to `query_logs` and computes today's total spend for the budget cap |

### `src/repolens/evals/` — proving it works

| File | What it does |
|---|---|
| `dataset.py` | Loads the YAML question sets and validates them (full 40-character commit SHA, unique ids, known categories, sane line ranges). Whether expected files and symbols really exist is checked by `scripts/check_datasets.py` and, at run time, by the runner's warnings |
| `metrics.py` | Computes Recall@k, MRR, citation validity and latency percentiles |
| `judge.py` | Asks the judge model (`JUDGE_MODEL`) to grade answers against reference answers, returning a structured score |
| `runner.py` | Makes sure each repo is indexed at its pinned commit, resolves expected symbols to line ranges, then runs every question with every strategy (in parallel, with an on-disk cache so re-runs are cheap). `--retrieval-only` skips the LLM |
| `report.py` | Writes the comparison table and analysis as markdown and JSON |

### `src/repolens/web/` — the website

| File | What it does |
|---|---|
| `app.py` | The app factory (`create_app`): opens the database pool on startup, serves static files and templates, gives each request an id, adds security headers (a strict Content-Security-Policy), and logs one line per request |
| `api.py` | JSON and streaming endpoints: submit a repo (reusing an index from the last 24 hours without calling GitHub), check indexing progress, ask a question (streamed), stats, health check. Logs one line per finished or failed question |
| `pages.py` | Serves the HTML pages: home, repo chat, stats |
| `sse.py` | Formats Server-Sent Events, and runs the (blocking) answer generators in a background thread so the server stays responsive, sending a keep-alive comment every 15 seconds |
| `schemas.py` | Pydantic models that validate request bodies (e.g. a question must be 1–1,000 characters) |
| `rate_limit.py` | Per-visitor token-bucket limits (separate for asking and indexing), keyed by a salted hash of the IP, plus the daily budget guard. In-memory, so per process |
| `templates/base.html` | Shared page layout (header, styles, scripts) |
| `templates/index.html` | Home page: paste a URL, example repos, recently indexed repos |
| `templates/repo.html` | The main screen: indexing progress, then the chat with mode toggle, live agent steps, sources and citations |
| `templates/stats.html` | Usage stats and the latest eval report |
| `static/app.css` | Styling |
| `static/app.js` | Browser logic: submits questions, reads the event stream, shows tokens and agent steps live, swaps in the final rendered answer |

### `evals/` — eval data

| File | What it does |
|---|---|
| `datasets/*.yaml` | Questions, expected locations and reference answers, one file per repo, each pinned to a commit |
| `README.md` | How the datasets were made and how to run the evals |
| `results/` | Generated reports (not committed, except the one quoted in the README) |

### `tests/` — automated tests

| File | What it does |
|---|---|
| `conftest.py` | Shared test setup: test settings (fake embedder/reranker), a separate test database, a fake GitHub clone, a pre-indexed sample repo, a fake LLM |
| `fakes.py` | A fake LLM client that returns scripted answers, tool calls and judge verdicts, so nothing calls a real API |
| `fixtures/sample_repo/` | A tiny Python + JavaScript project used as the test subject. `docs/NOTES.md` contains a prompt-injection attempt for the security tests |
| `unit/test_github.py` | URL validation: good URLs pass, malicious ones fail |
| `unit/test_file_filter.py` | Binaries, symlinks, lockfiles and secret files are skipped |
| `unit/test_ast_chunker.py` | Functions, classes, methods and JavaScript function assignments become correct chunks with correct line numbers |
| `unit/test_fixed_chunker.py` | Window sizes, overlap and markdown sections |
| `unit/test_repo_map.py` | The repo map's tree, key definitions and size cap |
| `unit/test_tokenize.py` | `getUserByID` → `get user by id`; stopwords removed |
| `unit/test_fusion.py` | RRF math matches a hand calculation |
| `unit/test_context_builder.py` | Token budget respected; chunks never cut in half |
| `unit/test_citations.py` | Citations parsed, validated and linked correctly |
| `unit/test_agent_tools.py` | Path normalisation blocks `../` tricks; tool schemas are strict |
| `unit/test_costs.py` | Token-to-dollar math |
| `unit/test_llm_errors.py` | Missing credentials become a clear, non-retryable error |
| `unit/test_gemini.py` | The Gemini client and embedder, with a stub instead of the network: tool conversion, thought signatures sent back, stop reasons, usage, structured output, errors, prompt prefixes and normalisation |
| `unit/test_eval_metrics.py` | Recall@k, MRR and percentiles on small hand-made examples |
| `unit/test_eval_datasets.py` | The shipped datasets load; malformed ones are rejected |
| `unit/test_web_helpers.py` | SSE formatting and keep-alives, token-bucket refill, `X-Forwarded-For` handling, IP hashing |
| `integration/test_db.py` | Schema, job queue and query helpers against a real Postgres |
| `integration/test_index_pipeline.py` | Indexes the sample repo; checks files, chunks and the cache hit |
| `integration/test_retrieval.py` | Real searches return the expected chunk near the top |
| `integration/test_answerer.py` | RAG answers stream, cite, refuse and respect the budget |
| `integration/test_agent_runner.py` | The agent loop with the fake LLM: tools run, evidence is tracked, budgets are enforced |
| `integration/test_eval_runner.py` | The eval harness end to end: retrieval-only runs, judged runs, caching, reports |
| `integration/test_api.py` | The web API end to end: submit, index, ask, parse the stream, validation errors, rate limits, budget guard, pages |
| `integration/test_security.py` | Runaway regexes are stopped, `read_file` can't escape the repo, and the prompt-injection file causes no side effects |

Integration tests need Postgres (`make db-up`); without it they are skipped, not failed.

---

## 12. How the processes fit together

```
 Browser ──HTTP──► web (FastAPI)
                    │  POST /api/repos ─────────► inserts repo + index_job ──┐
                    │  GET  /api/repos/{id}/events ◄─ reads job progress ◄──┤
                    │  POST /api/repos/{id}/ask ──► retrieval + LLM ───►   │ stream back
                    ▼                                                         │
                 Postgres ◄────────────── worker (polls index_jobs) ◄─────────┘
                 (repos, files, chunks,     clones → chunks → embeds → stores
                  vectors, jobs, logs)
```

- **Why a separate worker?** Indexing can take minutes. Doing it inside a web request would time out and block the server. A job queue in Postgres (`FOR UPDATE SKIP LOCKED` lets several workers share it safely) avoids adding Redis or Celery.
- **Why store file contents in Postgres?** So the web process and the agent's tools never need the clone on disk. The worker and web can run on different machines, and the clone can be deleted right after indexing.

---

## 13. Interview prep: questions you will be asked

**"Why not just put the whole repo in the context window?"**
Cost and latency grow with every token, quality drops when the relevant part is buried in a lot of noise, and big repos don't fit anyway. Retrieval sends about 14k targeted tokens instead of millions. The eval compares accuracy and cost directly.

**"Why AST chunking instead of fixed-size chunks?"**
Fixed windows split functions in half and mix unrelated code. AST chunks are complete units with names and signatures, which improves both embedding quality and citation precision. The `baseline` vs `ast` rows of the eval table quantify it.

**"Why hybrid search?"**
Embeddings capture meaning but are fuzzy on exact identifiers; keyword search is exact but misses paraphrases. Code questions mix both ("where is `SESSION_COOKIE_NAME` used for security?"). `ast` vs `hybrid` shows the gain.

**"Why a reranker if you already have search?"**
Search compares precomputed vectors, which is fast but shallow. A cross-encoder reads the question and chunk together, which is slower but more precise. Running it only on 40 candidates gives most of the precision at low cost.

**"How do you know the answers are correct?"**
A 100-question eval with script-checked expected locations, retrieval metrics, an LLM judge you can calibrate against your own grades, and citation validation in code. Plus pinned commits for reproducibility.

**"When would you use the agent instead of RAG?"**
Multi-hop "flow" questions where the answer spans files. The eval shows the accuracy gain and cost multiple per category, which supports routing by question type.

**"What are the failure modes?"**
Huge monorepos (limits), generated code, languages without tree-sitter support (fallback windows), questions about runtime behaviour that isn't visible in source, and LLM-judge bias (mitigated by calibration).

**"How would you scale it?"**
More workers (the queue already supports it), a shared rate limiter (Redis), incremental re-indexing by file hash, partitioning `chunks` by repo, and moving the vector index to a dedicated store if it grows past what one Postgres instance handles well.

**"How do you handle prompt injection?"**
Repo text is marked as data in the prompts, tools are read-only and bounded, output is sanitised before rendering, and there are no secrets in the model's context. The worst case is a wrong answer, which citation validation makes visible.
