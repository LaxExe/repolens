"use client";

import { useState } from "react";
import { Check, Copy, Download, ExternalLink, Terminal } from "lucide-react";

type InstallTab = "local" | "docker" | "cli";

const COMMANDS: Record<
  InstallTab,
  { label: string; note: string; code: string }
> = {
  local: {
    label: "Local (uv + Postgres)",
    note: "Requires Python 3.12+, uv, Docker (for PostgreSQL + pgvector), and a free-tier Gemini API key.",
    code: `git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env       # set GEMINI_API_KEY=... (never commit it)
make setup                 # uv sync
make db-up                 # start PostgreSQL 16 + pgvector
make db-init               # create tables, HNSW and GIN indexes
make worker                # terminal 1: background indexer
make dev                   # terminal 2: web UI at http://localhost:8000`,
  },
  docker: {
    label: "Docker Compose",
    note: "Runs PostgreSQL + pgvector, the FastAPI web app, and the background worker together.",
    code: `git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env                      # add GEMINI_API_KEY=...
docker compose --profile app up --build   # postgres + web + worker`,
  },
  cli: {
    label: "CLI workflow",
    note: "Index, inspect retrieval rankings stage by stage, ask in RAG or Agent mode, and run evals.",
    code: `# Index any public repository (pin a commit with --commit <sha>)
repolens index https://github.com/psf/requests

# Inspect hybrid retrieval scores stage by stage
repolens search psf/requests "where are retries configured" --strategy hybrid

# Ask in RAG mode or multi-file Agent mode
repolens ask psf/requests "How does Session.send pick a transport adapter?"
repolens ask psf/requests "Trace requests.get() down to the socket" --mode agent --show-sources

# Measure retrieval quality without LLM calls
repolens eval --retrieval-only`,
  },
};

const COMPARE_ROWS = [
  {
    feature: "Repository size",
    browser: "Small repos (up to 120 priority files)",
    full: "Up to 5,000 files / 200 MB (configurable)",
  },
  {
    feature: "Chunking",
    browser: "Structural symbol & heading chunker",
    full: "Full tree-sitter AST parser (Py, JS/TS, Go, Java, Rust)",
  },
  {
    feature: "Search & Storage",
    browser: "Stateless per-session BM25 + optional Gemini embeddings + RRF",
    full: "Persistent PostgreSQL 16 + pgvector (HNSW) + GIN FTS + optional reranker",
  },
  {
    feature: "Answering modes",
    browser: "RAG cited answers + zero-key code retrieval",
    full: "RAG mode + 5-tool Agent mode + HTTP SSE API",
  },
  {
    feature: "Evaluations & Stats",
    browser: "—",
    full: "100-question eval harness, judge calibration, /stats cost dashboard",
  },
];

export function DownloadSection() {
  const [tab, setTab] = useState<InstallTab>("local");
  const [copied, setCopied] = useState(false);

  const current = COMMANDS[tab];

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(current.code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard blocked in non-HTTPS contexts.
    }
  }

  return (
    <section
      id="download"
      className="scroll-mt-20 border-t py-16 sm:py-20"
      style={{ borderColor: "var(--border)" }}
    >
      <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
        <div className="max-w-2xl">
          <p
            className="font-mono text-[12px] uppercase tracking-wider"
            style={{ color: "var(--accent)" }}
          >
            Download &amp; self-host
          </p>
          <h2 className="mt-2 text-[26px] font-semibold tracking-[-0.025em] sm:text-[30px]">
            Run the full tool locally for large repos, Agent mode, and evals.
          </h2>
          <p
            className="mt-3 text-[15px] leading-[1.65]"
            style={{ color: "var(--text-secondary)" }}
          >
            RepoLens is MIT-licensed Python. Download the source archive directly, clone from
            GitHub, or launch the entire PostgreSQL + pgvector stack with one Docker Compose
            command.
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap gap-2">
          <a
            href="https://github.com/LaxExe/repolens/archive/refs/heads/main.zip"
            className="inline-flex h-10 items-center gap-2 rounded-lg px-4 text-[13.5px] font-medium text-white transition-opacity hover:opacity-90"
            style={{ backgroundColor: "var(--accent-solid)" }}
          >
            <Download className="h-4 w-4" />
            Download .zip
          </a>
          <a
            href="https://github.com/LaxExe/repolens/archive/refs/heads/main.tar.gz"
            className="inline-flex h-10 items-center gap-2 rounded-lg border px-4 text-[13.5px] font-medium transition-colors hover:bg-[var(--surface)]"
            style={{ borderColor: "var(--border)", color: "var(--text)" }}
          >
            <Download className="h-4 w-4" />
            .tar.gz
          </a>
          <a
            href="https://github.com/LaxExe/repolens"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-10 items-center gap-1.5 rounded-lg border px-4 text-[13.5px] font-medium transition-colors hover:bg-[var(--surface)]"
            style={{ borderColor: "var(--border)", color: "var(--text)" }}
          >
            Source on GitHub
            <ExternalLink className="h-3.5 w-3.5" style={{ color: "var(--text-muted)" }} />
          </a>
        </div>
      </div>

      {/* Tabbed terminal instructions */}
      <div
        className="mt-8 overflow-hidden rounded-xl border"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-raised)" }}
      >
        <div
          className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2 sm:px-4"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
        >
          <div className="flex flex-wrap items-center gap-1">
            {(Object.keys(COMMANDS) as InstallTab[]).map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setTab(key);
                  setCopied(false);
                }}
                className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[12.5px] font-medium transition-colors"
                style={{
                  backgroundColor: tab === key ? "var(--bg)" : "transparent",
                  color: tab === key ? "var(--text)" : "var(--text-secondary)",
                  boxShadow: tab === key ? "inset 0 0 0 1px var(--border)" : "none",
                }}
              >
                <Terminal className="h-3.5 w-3.5" />
                {COMMANDS[key].label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={copyCode}
            className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[12px] font-medium transition-colors hover:bg-[var(--bg)]"
            style={{ borderColor: "var(--border)", color: "var(--text-secondary)" }}
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5" style={{ color: "var(--verified)" }} />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                Copy
              </>
            )}
          </button>
        </div>

        <div className="p-4 sm:p-5">
          <p className="mb-3 text-[13px]" style={{ color: "var(--text-secondary)" }}>
            {current.note}
          </p>
          <pre
            className="overflow-x-auto rounded-lg border p-4 font-mono text-[12.5px] leading-[1.65]"
            style={{
              backgroundColor: "var(--code-bg)",
              borderColor: "var(--border)",
              color: "var(--text)",
            }}
          >
            <code>{current.code}</code>
          </pre>
        </div>
      </div>

      {/* Browser vs Full Tool comparison */}
      <div className="mt-10">
        <h3 className="text-[15px] font-semibold tracking-tight">
          Browser Playground vs. Full Self-Hosted Tool
        </h3>
        <div
          className="mt-3 overflow-x-auto rounded-xl border"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-raised)" }}
        >
          <table className="w-full min-w-[580px] border-collapse text-left text-[13px]">
            <thead>
              <tr
                className="border-b font-mono text-[11px] uppercase tracking-wider"
                style={{
                  borderColor: "var(--border)",
                  backgroundColor: "var(--surface)",
                  color: "var(--text-muted)",
                }}
              >
                <th className="px-4 py-3 font-medium">Capability</th>
                <th className="px-4 py-3 font-medium">Browser Playground (Vercel)</th>
                <th className="px-4 py-3 font-medium">Full Tool (CLI / Docker)</th>
              </tr>
            </thead>
            <tbody>
              {COMPARE_ROWS.map((row) => (
                <tr
                  key={row.feature}
                  className="border-b last:border-b-0"
                  style={{ borderColor: "var(--border)" }}
                >
                  <td className="px-4 py-3 font-medium">{row.feature}</td>
                  <td className="px-4 py-3" style={{ color: "var(--text-secondary)" }}>
                    {row.browser}
                  </td>
                  <td className="px-4 py-3" style={{ color: "var(--text)" }}>
                    {row.full}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
