import type React from "react";

const AGENT_TOOLS = [
  { name: "search_code", desc: "Hybrid vector + keyword search over indexed chunks" },
  { name: "find_symbol", desc: "Jump directly to class, function, or method definitions" },
  { name: "read_file", desc: "Read bounded line ranges straight from PostgreSQL" },
  { name: "grep_code", desc: "Regex search with ReDoS timeout protection across files" },
  { name: "list_directory", desc: "Inspect folder structure without touching disk" },
];

const ABLATION_STRATEGIES = [
  {
    name: "baseline",
    chunking: "60-line windows",
    vector: true,
    keywordRrf: false,
    rerank: false,
    agent: false,
    note: "Fixed-size baseline",
  },
  {
    name: "ast",
    chunking: "tree-sitter AST",
    vector: true,
    keywordRrf: false,
    rerank: false,
    agent: false,
    note: "Function & class units",
  },
  {
    name: "hybrid",
    chunking: "tree-sitter AST",
    vector: true,
    keywordRrf: true,
    rerank: false,
    agent: false,
    note: "Default strategy",
  },
  {
    name: "hybrid_rerank",
    chunking: "tree-sitter AST",
    vector: true,
    keywordRrf: true,
    rerank: true,
    agent: false,
    note: "Cross-encoder on top 40",
  },
  {
    name: "agent",
    chunking: "tree-sitter AST",
    vector: true,
    keywordRrf: true,
    rerank: true,
    agent: true,
    note: "Read-only tool loop (≤12 steps)",
  },
];

const ENGINEERING_CHOICES: Array<{ title: string; body: React.ReactNode }> = [
  {
    title: "PostgreSQL + pgvector as one store",
    body: (
      <>
        Relational metadata, HNSW vectors, GIN full-text indexes, file contents, query logs, and the
        background job queue (
        <code className="rounded px-1 py-0.5 font-mono text-[12px]" style={{ backgroundColor: "var(--code-bg)" }}>
          FOR UPDATE SKIP LOCKED
        </code>
        ) live in one database with transactional writes.
      </>
    ),
  },
  {
    title: "Untrusted-input security model",
    body: (
      <>
        Repository code is never executed or imported. Git runs without a shell, submodules, or LFS;
        symlinks and secret files (
        <code className="rounded px-1 py-0.5 font-mono text-[12px]" style={{ backgroundColor: "var(--code-bg)" }}>
          .env
        </code>
        , keys) are skipped; regexes enforce timeouts; pages send a strict CSP.
      </>
    ),
  },
  {
    title: "Custom agent loop, no black-box framework",
    body: "Writing the tool loop directly behind one provider interface (Gemini or Anthropic) enforces hard step budgets, output caps, and exact evidence tracking for citation validation.",
  },
  {
    title: "Cost & latency visibility",
    body: (
      <>
        Every question logs stage timings, token usage, cache hit rate, and estimated USD cost.
        Per-IP rate limits and a global{" "}
        <code className="rounded px-1 py-0.5 font-mono text-[12px]" style={{ backgroundColor: "var(--code-bg)" }}>
          DAILY_BUDGET_USD
        </code>{" "}
        cap protect public deployments.
      </>
    ),
  },
];

export function ModesAndArchitecture() {
  return (
    <>
      {/* RAG vs Agent */}
      <section
        id="modes"
        className="scroll-mt-20 border-t py-16 sm:py-20"
        style={{ borderColor: "var(--border)" }}
      >
        <div className="max-w-2xl">
          <p
            className="font-mono text-[12px] uppercase tracking-wider"
            style={{ color: "var(--accent)" }}
          >
            Two answering modes
          </p>
          <h2 className="mt-2 text-[26px] font-semibold tracking-[-0.025em] sm:text-[30px]">
            Fast single-pass RAG when you know what to ask. Agent mode when you need to trace a flow.
          </h2>
        </div>

        <div className="mt-8 grid gap-6 md:grid-cols-2">
          {/* RAG Card */}
          <div
            className="flex flex-col rounded-xl border p-6"
            style={{
              borderColor: "var(--border)",
              backgroundColor: "var(--surface-raised)",
            }}
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[17px] font-semibold tracking-tight">RAG Mode</h3>
              <span
                className="rounded border px-2 py-0.5 font-mono text-[11px]"
                style={{
                  borderColor: "var(--accent-border)",
                  backgroundColor: "var(--accent-soft)",
                  color: "var(--accent)",
                }}
              >
                default · fast &amp; low cost
              </span>
            </div>
            <p
              className="mt-3 text-[14px] leading-[1.65]"
              style={{ color: "var(--text-secondary)" }}
            >
              Runs hybrid search once, takes the top 8 chunks plus the repo map, and streams an
              answer in a single model call. Best for locating definitions, understanding a module,
              or checking configuration behavior.
            </p>
            <dl
              className="mt-5 grid grid-cols-2 gap-3 border-t pt-4 text-[12.5px]"
              style={{ borderColor: "var(--border)" }}
            >
              <div>
                <dt className="font-mono text-[11px]" style={{ color: "var(--text-muted)" }}>
                  MODEL CALLS
                </dt>
                <dd className="mt-0.5 font-medium">1 call (streamed via SSE)</dd>
              </div>
              <div>
                <dt className="font-mono text-[11px]" style={{ color: "var(--text-muted)" }}>
                  BEST FOR
                </dt>
                <dd className="mt-0.5 font-medium">Locate, explain, overview</dd>
              </div>
              <div>
                <dt className="font-mono text-[11px]" style={{ color: "var(--text-muted)" }}>
                  EVIDENCE BASIS
                </dt>
                <dd className="mt-0.5 font-medium">Top 8 retrieved chunks</dd>
              </div>
              <div>
                <dt className="font-mono text-[11px]" style={{ color: "var(--text-muted)" }}>
                  AVAILABLE IN
                </dt>
                <dd className="mt-0.5 font-medium">Browser + CLI + Web UI</dd>
              </div>
            </dl>
          </div>

          {/* Agent Card */}
          <div
            className="flex flex-col rounded-xl border p-6"
            style={{
              borderColor: "var(--border)",
              backgroundColor: "var(--surface-raised)",
            }}
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[17px] font-semibold tracking-tight">Agent Mode</h3>
              <span
                className="rounded border px-2 py-0.5 font-mono text-[11px]"
                style={{
                  borderColor: "var(--border)",
                  backgroundColor: "var(--surface)",
                  color: "var(--text-secondary)",
                }}
              >
                multi-step · ≤12 tool rounds
              </span>
            </div>
            <p
              className="mt-3 text-[14px] leading-[1.65]"
              style={{ color: "var(--text-secondary)" }}
            >
              Gives the model five read-only tools backed by PostgreSQL (never the filesystem or
              internet) so it can follow call chains across files. Every tool call streams live, and
              citations are verified strictly against lines the tools returned.
            </p>
            <ul
              className="mt-5 space-y-1.5 border-t pt-4 text-[12.5px]"
              style={{ borderColor: "var(--border)" }}
            >
              {AGENT_TOOLS.map((tool) => (
                <li key={tool.name} className="flex items-baseline gap-2.5">
                  <code
                    className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[11.5px]"
                    style={{ backgroundColor: "var(--code-bg)", color: "var(--text)" }}
                  >
                    {tool.name}
                  </code>
                  <span style={{ color: "var(--text-secondary)" }}>{tool.desc}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* Evaluation & Engineering Decisions */}
      <section
        id="evaluation"
        className="scroll-mt-20 border-t py-16 sm:py-20"
        style={{ borderColor: "var(--border)" }}
      >
        <div className="max-w-2xl">
          <p
            className="font-mono text-[12px] uppercase tracking-wider"
            style={{ color: "var(--accent)" }}
          >
            Evaluation harness
          </p>
          <h2 className="mt-2 text-[26px] font-semibold tracking-[-0.025em] sm:text-[30px]">
            Built to measure what each retrieval technique is actually worth.
          </h2>
          <p
            className="mt-3 text-[15px] leading-[1.65]"
            style={{ color: "var(--text-secondary)" }}
          >
            RepoLens ships with a 100-question evaluation suite across five pinned repositories
            (Flask, FastAPI, Requests, Click, and Express: 32 locate, 41 explain, 22 multi-file
            flow, and 5 overview). Every row in the ablation adds one component, measuring Recall@5,
            Recall@10, MRR, calibrated LLM judge pass rate, groundedness, citation validity, cost,
            and p50/p95 latency.
          </p>
        </div>

        <div
          className="mt-8 overflow-x-auto rounded-xl border"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-raised)" }}
        >
          <table className="w-full min-w-[620px] border-collapse text-left text-[13px]">
            <thead>
              <tr
                className="border-b font-mono text-[11px] uppercase tracking-wider"
                style={{
                  borderColor: "var(--border)",
                  backgroundColor: "var(--surface)",
                  color: "var(--text-muted)",
                }}
              >
                <th className="px-4 py-3 font-medium">Strategy</th>
                <th className="px-4 py-3 font-medium">Chunking</th>
                <th className="px-4 py-3 font-medium">Vector</th>
                <th className="px-4 py-3 font-medium">Keyword + RRF</th>
                <th className="px-4 py-3 font-medium">Reranker</th>
                <th className="px-4 py-3 font-medium">Agent tools</th>
                <th className="px-4 py-3 font-medium">Role</th>
              </tr>
            </thead>
            <tbody>
              {ABLATION_STRATEGIES.map((row) => (
                <tr
                  key={row.name}
                  className="border-b last:border-b-0"
                  style={{ borderColor: "var(--border)" }}
                >
                  <td className="px-4 py-3 font-mono font-medium">
                    <code>{row.name}</code>
                  </td>
                  <td className="px-4 py-3" style={{ color: "var(--text-secondary)" }}>
                    {row.chunking}
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {row.vector ? "✓" : "—"}
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {row.keywordRrf ? "✓" : "—"}
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {row.rerank ? "✓" : "—"}
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {row.agent ? "✓" : "—"}
                  </td>
                  <td className="px-4 py-3 text-[12.5px]" style={{ color: "var(--text-secondary)" }}>
                    {row.note}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <p className="mt-3 text-[12.5px]" style={{ color: "var(--text-muted)" }}>
          Run <code>repolens eval --retrieval-only</code> for free retrieval metrics (no LLM calls),
          or <code>repolens eval</code> + <code>repolens eval-calibrate</code> to compare the judge
          against hand-graded answers. Results are cached by question and config hash—no synthetic
          benchmarks are fabricated on this page.
        </p>

        {/* Engineering decisions */}
        <div className="mt-12 grid gap-6 sm:grid-cols-2">
          {ENGINEERING_CHOICES.map((choice) => (
            <div
              key={choice.title}
              className="rounded-xl border p-5"
              style={{
                borderColor: "var(--border)",
                backgroundColor: "var(--surface)",
              }}
            >
              <h3 className="text-[14.5px] font-semibold tracking-tight">{choice.title}</h3>
              <p
                className="mt-2 text-[13.5px] leading-[1.6]"
                style={{ color: "var(--text-secondary)" }}
              >
                {choice.body}
              </p>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
