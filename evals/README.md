# Evaluation

RepoLens is measured on 100 questions about five public repositories, each pinned to a
commit so results are reproducible:

| Dataset | Repository | Language | Questions |
|---|---|---|---|
| `flask` | pallets/flask | Python | 20 |
| `fastapi` | fastapi/fastapi | Python | 20 |
| `requests` | psf/requests | Python | 20 |
| `click` | pallets/click | Python | 20 |
| `express` | expressjs/express | JavaScript | 20 |

Question mix: 32 *locate* ("where is X?"), 41 *explain* ("how does X work?"), 22 *flow*
(tracing a path across functions) and 5 *overview*. Many questions name no identifiers, so
retrieval has to work from the description of the behaviour.

Each question lists the files and symbols (or line ranges) that answer it, plus a short
reference answer for the LLM judge.

## How the datasets were made

The questions and reference answers were drafted by Claude while reading the source at
the pinned commits. Every expected location was then checked by script: it must be an
indexed file, and each symbol must be found by the AST chunker exactly as the eval resolves
it. **A human review of the reference answers is still recommended** before treating the
numbers as final. Run the check yourself with:

```bash
# one checkout per dataset, named after the YAML file, at the pinned commit
uv run python scripts/check_datasets.py /path/to/checkouts
```

## Running

```bash
uv run repolens eval --retrieval-only        # Recall@k and MRR only: no LLM calls, no cost
uv run repolens eval --limit 5               # a quick paid smoke test
uv run repolens eval                         # everything (prints a cost estimate first)
uv run repolens eval-calibrate               # spot-check the judge against your own scores
```

Results go to `evals/results/<timestamp>/report.md` and `results.json`. Per-case results
are cached in `evals/results/cache/`, keyed by the question, strategy and configuration, so
re-runs only pay for what changed.
