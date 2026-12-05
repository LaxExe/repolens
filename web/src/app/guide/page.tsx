import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Navbar } from "@/components/Navbar";

export const metadata: Metadata = {
  title: "Technical Guide — RepoLens",
  description:
    "How RepoLens indexes repositories, merges vector and keyword search with RRF, runs its read-only agent loop, validates citations, and evaluates retrieval quality.",
};

const CONCEPTS = [
  {
    term: "AST chunking",
    meaning:
      "tree-sitter parses Python, JS, TS, Go, Java, and Rust at function, method, and class boundaries instead of cutting code mid-function.",
  },
  {
    term: "Context headers",
    meaning:
      "Each chunk is prepended with repo, file path, symbol name, and signature before embedding so isolated methods keep their context.",
  },
  {
    term: "Code tokenization",
    meaning:
      "Every identifier is indexed twice: joined (getuserbyid) and split (get user by id), with higher weight on paths, symbols, and signatures.",
  },
  {
    term: "Hybrid search + RRF",
    meaning:
      "Runs pgvector HNSW cosine search and Postgres GIN full-text search in parallel, merging both rankings by position with score = Σ 1 / (60 + rank).",
  },
  {
    term: "Citation validation",
    meaning:
      "Parses every [path:start-end] in the answer and verifies it overlaps lines actually provided to the model. Valid ones become commit-pinned GitHub links.",
  },
  {
    term: "Read-only agent",
    meaning:
      "A budgeted loop (≤12 steps) calling five Postgres-backed tools so multi-file flows can be traced without touching disk or the network.",
  },
];

const STRATEGIES = [
  { name: "baseline", chunker: "60-line windows", retrieval: "Vector only", notes: "Fixed-chunk baseline" },
  { name: "ast", chunker: "tree-sitter", retrieval: "Vector only", notes: "Measures AST chunking lift" },
  { name: "hybrid", chunker: "tree-sitter", retrieval: "Vector + FTS + RRF", notes: "Default strategy" },
  { name: "hybrid_rerank", chunker: "tree-sitter", retrieval: "Hybrid + cross-encoder", notes: "Reranks top 40 candidates" },
  { name: "agent", chunker: "tree-sitter", retrieval: "5 read-only tools", notes: "Multi-file flow questions" },
];

const MODULES = [
  { path: "src/repolens/ingest/", role: "GitHub shallow clone, secret/binary filter, tree-sitter + fixed chunkers, repo map" },
  { path: "src/repolens/embeddings/", role: "Gemini (gemini-embedding-2, 768d), Voyage AI, local, and fake embedders" },
  { path: "src/repolens/retrieval/", role: "Identifier tokenizer, pgvector HNSW, Postgres FTS, RRF fusion, optional reranker" },
  { path: "src/repolens/generation/", role: "Gemini & Claude clients, prompts, token-budgeted context builder, citation checker" },
  { path: "src/repolens/agent/", role: "search_code, find_symbol, read_file, grep_code, list_directory, and step-budgeted loop" },
  { path: "src/repolens/evals/", role: "100-question pinned dataset (5 repos), Recall@k, MRR, calibrated LLM judge, reports" },
  { path: "src/repolens/db/", role: "PostgreSQL 16 schema, connection pool, FOR UPDATE SKIP LOCKED job queue" },
  { path: "src/repolens/web/", role: "FastAPI app, SSE streaming endpoints, per-IP rate limits, daily USD spend guard" },
];

export default function GuidePage() {
  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="mx-auto max-w-[760px] px-5 pb-20 pt-10 sm:pt-14">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-[13px] text-[var(--text-secondary)] transition-colors hover:text-[var(--accent)]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to RepoLens
        </Link>

        <header className="mt-6 border-b pb-8" style={{ borderColor: "var(--border)" }}>
          <h1 className="text-[28px] font-semibold leading-[1.2] tracking-[-0.025em] sm:text-[32px]">
            RepoLens Technical Guide
          </h1>
          <p
            className="mt-2.5 text-[15px] leading-[1.65]"
            style={{ color: "var(--text-secondary)" }}
          >
            How RepoLens indexes public repositories at a pinned commit, retrieves code with hybrid
            search or read-only agent tools, verifies citations in code, and measures accuracy.
          </p>
          <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-[13px]">
            <a
              href="https://github.com/LaxExe/repolens/blob/main/docs/RepoLens_How_It_Works.md"
              target="_blank"
              rel="noopener noreferrer"
              className="text-[var(--accent)] underline underline-offset-4 transition-colors hover:text-[var(--accent-hover)]"
            >
              Markdown explainer on GitHub
            </a>
          </div>
        </header>

        <article className="space-y-12 pt-10 text-[14.5px] leading-[1.7]">
          {/* Core concepts */}
          <section>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">Core concepts</h2>
            <dl className="mt-4 divide-y" style={{ borderColor: "var(--border)" }}>
              {CONCEPTS.map((item) => (
                <div
                  key={item.term}
                  className="grid gap-1 py-3.5 sm:grid-cols-[160px_1fr] sm:gap-5"
                  style={{ borderColor: "var(--border)" }}
                >
                  <dt className="font-medium" style={{ color: "var(--text)" }}>
                    {item.term}
                  </dt>
                  <dd style={{ color: "var(--text-secondary)" }}>{item.meaning}</dd>
                </div>
              ))}
            </dl>
          </section>

          {/* Indexing */}
          <section className="border-t pt-10" style={{ borderColor: "var(--border)" }}>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">1. Indexing pipeline</h2>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              Indexing runs asynchronously in a background worker backed by PostgreSQL&apos;s{" "}
              <code>FOR UPDATE SKIP LOCKED</code> queue, keeping the web server responsive.
            </p>
            <ol
              className="mt-4 list-decimal space-y-2 pl-5"
              style={{ color: "var(--text-secondary)" }}
            >
              <li>
                <strong className="font-medium" style={{ color: "var(--text)" }}>
                  Validate &amp; pin commit:
                </strong>{" "}
                accepts only <code>https://github.com/&lt;owner&gt;/&lt;repo&gt;</code>, rejects
                private or oversized repos, and locks to one commit SHA. Repositories indexed within
                24 hours are reused immediately.
              </li>
              <li>
                <strong className="font-medium" style={{ color: "var(--text)" }}>
                  Safe shallow clone:
                </strong>{" "}
                runs <code>git</code> without a shell, credential prompts, submodules, or LFS, with
                a hard timeout. The temporary folder is always deleted afterward.
              </li>
              <li>
                <strong className="font-medium" style={{ color: "var(--text)" }}>
                  Filter &amp; parse:
                </strong>{" "}
                skips binaries, lockfiles, build folders, symlinks, and secrets (<code>.env</code>,{" "}
                <code>*.pem</code>, <code>*.key</code>). tree-sitter cuts Python, JS/TS, Go, Java,
                and Rust into function/class units; Markdown splits by headings; other files use
                60-line windows.
              </li>
              <li>
                <strong className="font-medium" style={{ color: "var(--text)" }}>
                  Embed &amp; commit atomically:
                </strong>{" "}
                chunks are embedded in batches with <code>gemini-embedding-2</code> (768 dimensions,
                L2-normalized) and written to PostgreSQL alongside full file text, the repo map, and
                HNSW + GIN indexes in a single transaction.
              </li>
            </ol>
          </section>

          {/* RAG & Agent */}
          <section className="border-t pt-10" style={{ borderColor: "var(--border)" }}>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">
              2. RAG query vs. Agent loop
            </h2>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              <strong className="font-medium" style={{ color: "var(--text)" }}>
                RAG mode
              </strong>{" "}
              embeds the question, retrieves the top 40 vector matches and top 40 keyword matches,
              merges them via Reciprocal Rank Fusion (<code>k = 60</code>), optionally reranks with
              a cross-encoder, and sends the top 8 line-numbered chunks plus the repo map to{" "}
              <code>gemini-3.1-flash-lite</code> (or Claude). Tokens stream to the browser over
              Server-Sent Events.
            </p>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              <strong className="font-medium" style={{ color: "var(--text)" }}>
                Agent mode
              </strong>{" "}
              lets the model investigate multi-file questions across up to 12 tool rounds using five
              read-only Postgres tools: <code>search_code</code>, <code>find_symbol</code>,{" "}
              <code>read_file</code>, <code>grep_code</code>, and <code>list_directory</code>. Every
              tool call streams live to the UI, and if the step or token budget runs out, one final
              call with tools disabled asks the model to answer from what it has read.
            </p>
          </section>

          {/* Citation checking */}
          <section className="border-t pt-10" style={{ borderColor: "var(--border)" }}>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">
              3. Citation verification &amp; security
            </h2>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              Asking a model to cite sources is not enough on its own. After generation, RepoLens
              parses every <code>[path:start-end]</code> reference and checks three conditions in
              code: the file exists at that commit, the line range is within the file&apos;s bounds,
              and the range overlaps code actually returned to the model (retrieved chunks in RAG
              mode, or tool output ranges in Agent mode). Valid citations render as GitHub
              permalinks pinned to the commit SHA; invalid ones are visibly struck through.
            </p>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              Repository contents are never executed or imported, prompts isolate code inside{" "}
              <code>&lt;chunk&gt;</code> data tags to resist prompt injection, regex grep enforces a
              timeout to prevent ReDoS, Markdown rendering disables raw HTML, and public deployments
              are guarded by per-IP rate limits and <code>DAILY_BUDGET_USD</code>.
            </p>
          </section>

          {/* Evaluation */}
          <section className="border-t pt-10" style={{ borderColor: "var(--border)" }}>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">4. Evaluation suite</h2>
            <p className="mt-3" style={{ color: "var(--text-secondary)" }}>
              A 100-question benchmark across Flask, FastAPI, Requests, Click, and Express (32
              locate, 41 explain, 22 flow, 5 overview) compares five strategies where each row adds
              one component. Run <code>repolens eval --retrieval-only</code> for free Recall@5,
              Recall@10, and MRR numbers, or <code>repolens eval</code> +{" "}
              <code>repolens eval-calibrate</code> for calibrated LLM-judge pass rates,
              groundedness, citation validity, cost, and latency.
            </p>

            <div
              className="mt-4 overflow-x-auto rounded-lg border"
              style={{ borderColor: "var(--border)" }}
            >
              <table className="w-full min-w-[520px] border-collapse text-left text-[13px]">
                <thead>
                  <tr
                    className="border-b font-mono text-[11.5px]"
                    style={{
                      borderColor: "var(--border)",
                      backgroundColor: "var(--surface)",
                      color: "var(--text-muted)",
                    }}
                  >
                    <th className="px-3.5 py-2.5 font-medium">Strategy</th>
                    <th className="px-3.5 py-2.5 font-medium">Chunking</th>
                    <th className="px-3.5 py-2.5 font-medium">Retrieval</th>
                    <th className="px-3.5 py-2.5 font-medium">Purpose</th>
                  </tr>
                </thead>
                <tbody>
                  {STRATEGIES.map((s) => (
                    <tr
                      key={s.name}
                      className="border-b last:border-b-0"
                      style={{ borderColor: "var(--border)" }}
                    >
                      <td className="px-3.5 py-2.5 font-mono font-medium">{s.name}</td>
                      <td className="px-3.5 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {s.chunker}
                      </td>
                      <td className="px-3.5 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {s.retrieval}
                      </td>
                      <td className="px-3.5 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {s.notes}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Codebase layout */}
          <section className="border-t pt-10" style={{ borderColor: "var(--border)" }}>
            <h2 className="text-[19px] font-semibold tracking-[-0.02em]">Codebase layout</h2>
            <dl className="mt-4 divide-y" style={{ borderColor: "var(--border)" }}>
              {MODULES.map((m) => (
                <div
                  key={m.path}
                  className="grid gap-1 py-3 sm:grid-cols-[210px_1fr] sm:gap-4"
                  style={{ borderColor: "var(--border)" }}
                >
                  <dt className="font-mono text-[12.5px]" style={{ color: "var(--text)" }}>
                    {m.path}
                  </dt>
                  <dd className="text-[13.5px]" style={{ color: "var(--text-secondary)" }}>
                    {m.role}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        </article>
      </main>
    </div>
  );
}
