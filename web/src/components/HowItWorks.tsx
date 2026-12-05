"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronDown } from "lucide-react";
import { PipelineDiagram } from "./PipelineDiagram";

const PARTS = [
  {
    id: "indexing",
    mode: "indexing" as const,
    initialStep: 2,
    defaultOpen: true,
    heading: "1. Indexing",
    subtitle: "Commit-pinned clone → filter → tree-sitter AST → PostgreSQL + pgvector",
    description:
      "Paste a public GitHub URL and a background worker shallow-clones that single commit SHA. Lockfiles, binaries, and likely secrets are filtered out, tree-sitter splits source code into whole functions and classes with contextual headers, and everything is stored atomically in PostgreSQL alongside pgvector embeddings and a full-text index.",
  },
  {
    id: "rag-query",
    mode: "rag" as const,
    initialStep: 2,
    defaultOpen: false,
    heading: "2. RAG query",
    subtitle: "Vector + identifier keyword search → RRF merge → cited stream",
    description:
      "Fast single-call answering for locate and explain questions. Your question runs through semantic vector search and identifier-aware keyword search in parallel, Reciprocal Rank Fusion merges both rankings into the top 8 chunks, and the model streams an answer whose [path:start-end] citations are checked in code against the exact lines shown.",
  },
  {
    id: "agent-loop",
    mode: "agent" as const,
    initialStep: 2,
    defaultOpen: false,
    heading: "3. Agent loop",
    subtitle: "5 read-only Postgres tools (≤12 steps) → evidence log → citation check",
    description:
      "For questions that trace behavior across several files, the model drives a budgeted loop (up to 12 steps) over five read-only PostgreSQL tools: search_code, find_symbol, read_file, grep_code, and list_directory. Every returned line range is recorded as evidence so citations to unread lines are caught and flagged.",
  },
];

export function HowItWorks() {
  const [openMap, setOpenMap] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(PARTS.map((p) => [p.id, p.defaultOpen]))
  );

  function toggle(id: string) {
    setOpenMap((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  return (
    <section
      id="how-it-works"
      className="scroll-mt-16 border-t py-14"
      style={{ borderColor: "var(--border)" }}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[20px] font-semibold tracking-[-0.02em]">How it works</h2>
        <Link
          href="/guide"
          className="text-[13px] text-[var(--text-secondary)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
        >
          Full technical guide &rarr;
        </Link>
      </div>

      <div className="mt-6 space-y-3">
        {PARTS.map((part) => {
          const isOpen = Boolean(openMap[part.id]);
          return (
            <div
              key={part.id}
              id={part.id}
              className="scroll-mt-16 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface-raised)]"
            >
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => toggle(part.id)}
                className="group flex w-full items-center justify-between gap-4 px-4 py-3.5 text-left transition-colors hover:bg-[var(--surface)]"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                    <h3 className="text-[15px] font-semibold tracking-[-0.015em] text-[var(--text)] transition-colors group-hover:text-[var(--accent)]">
                      {part.heading}
                    </h3>
                    {!isOpen && (
                      <span className="truncate font-mono text-[12px] text-[var(--text-muted)]">
                        {part.subtitle}
                      </span>
                    )}
                  </div>
                </div>
                <ChevronDown
                  className={`h-4 w-4 shrink-0 text-[var(--text-muted)] transition-transform duration-150 group-hover:text-[var(--text)] ${
                    isOpen ? "rotate-180" : ""
                  }`}
                />
              </button>

              {isOpen && (
                <div className="space-y-4 border-t border-[var(--border)] p-4">
                  <p className="text-[14px] leading-[1.65] text-[var(--text-secondary)]">
                    {part.description}
                  </p>
                  <PipelineDiagram mode={part.mode} initialStep={part.initialStep} />
                </div>
              )}
            </div>
          );
        })}
      </div>

      <p className="mt-8 text-[13.5px] leading-[1.6] text-[var(--text-secondary)]">
        Includes a 100-question eval suite across Flask, FastAPI, Requests, Click, and Express
        comparing five retrieval strategies (<code>repolens eval</code>).{" "}
        <Link
          href="/guide"
          className="text-[var(--text)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
        >
          Read the full technical guide &rarr;
        </Link>
      </p>
    </section>
  );
}
