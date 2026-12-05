"use client";

import { useEffect, useState } from "react";
import { Pause, Play } from "lucide-react";

export type FlowMode = "rag" | "indexing" | "agent";

interface StepDetail {
  id: string;
  label: string;
  sample: string;
  summary: string;
}

const FLOW_META: Record<FlowMode, { title: string; steps: StepDetail[] }> = {
  indexing: {
    title: "Indexing pipeline",
    steps: [
      {
        id: "clone",
        label: "Resolve & clone",
        sample: "https://github.com/psf/requests  →  pin commit 7f694b7 (shallow clone)",
        summary:
          "Pins one exact commit SHA so links never drift. Re-requests within 24h reuse the cached index.",
      },
      {
        id: "filter",
        label: "Filter files",
        sample: "skip lockfiles, binaries, vendor/, symlinks, .env  →  64 source files",
        summary:
          "Removes noise and likely secrets before parsing; repository code is never executed.",
      },
      {
        id: "ast",
        label: "tree-sitter AST",
        sample: "split at def / class / method boundaries + prepend file & signature header",
        summary:
          "Keeps functions whole across Python, JS/TS, Go, Java, and Rust; builds a compact repo map.",
      },
      {
        id: "embed",
        label: "Embed chunks",
        sample: "gemini-embedding-2  →  768-dim L2-normalized vectors (batched)",
        summary:
          "Turns each contextualized chunk into a vector capturing what the code does.",
      },
      {
        id: "store",
        label: "PostgreSQL",
        sample: "1 transaction: files + chunks + pgvector HNSW + GIN full-text index",
        summary:
          "Writes everything atomically in one database, then deletes the temporary clone from disk.",
      },
    ],
  },
  rag: {
    title: "RAG query pipeline",
    steps: [
      {
        id: "question",
        label: "Question",
        sample: '"How does Session.send pick a transport adapter?"',
        summary: "Checks rate limits and daily budget, then dispatches two searches in parallel.",
      },
      {
        id: "search",
        label: "Hybrid search",
        sample: "vector(top 40, pgvector HNSW)  +  keyword(top 40, split identifiers)",
        summary:
          "Vector search finds semantic matches; keyword search splits camelCase/snake_case symbols.",
      },
      {
        id: "rrf",
        label: "RRF merge",
        sample: "score = Σ 1 / (60 + rank)  →  top 8 chunks",
        summary:
          "Combines both rankings by position without normalizing scores, then keeps the best 8 chunks.",
      },
      {
        id: "llm",
        label: "LLM stream",
        sample: "repo_map + 8 numbered chunks  →  gemini-3.1-flash-lite (SSE)",
        summary:
          "Streams an answer grounded only in the excerpts; repo text is treated strictly as data.",
      },
      {
        id: "verify",
        label: "Citation check",
        sample: "[src/requests/sessions.py:673-745]  →  overlaps evidence ✓  →  GitHub link",
        summary:
          "Validates every [path:start-end] in code against shown lines. Unseen ranges are flagged.",
      },
    ],
  },
  agent: {
    title: "Agent loop",
    steps: [
      {
        id: "question",
        label: "Question + map",
        sample: '"Trace requests.get() down to the socket"  +  repo_map',
        summary:
          "Starts with the question and directory/symbol map so the model knows where to look first.",
      },
      {
        id: "planner",
        label: "Agent step",
        sample: 'find_symbol("get")  →  read_file("src/requests/sessions.py", 500, 620)',
        summary:
          "Decides which read-only tools to call next (in parallel when independent), up to 12 steps.",
      },
      {
        id: "tools",
        label: "Read-only tools",
        sample: "search_code · find_symbol · read_file · grep_code · list_directory",
        summary:
          "Every tool queries PostgreSQL with bounded output and regex timeouts—never disk or network.",
      },
      {
        id: "evidence",
        label: "Evidence log",
        sample: "recorded ranges: api.py:62-75, sessions.py:570-615, adapters.py:485-540",
        summary:
          "Tracks every exact line range returned by tools across the entire multi-file trace.",
      },
      {
        id: "verify",
        label: "Citation check",
        sample: "every [path:start-end] checked against recorded tool evidence ✓",
        summary:
          "Links verified citations to the pinned commit and flags any lines the agent never actually read.",
      },
    ],
  },
};

interface NodeProps {
  x: number;
  y: number;
  w: number;
  h: number;
  title: string;
  sub: string;
  active: boolean;
  verified?: boolean;
  onClick: () => void;
}

function DiagramNode({ x, y, w, h, title, sub, active, verified, onClick }: NodeProps) {
  const stroke = active
    ? verified
      ? "var(--verified)"
      : "var(--accent)"
    : "var(--border-strong)";
  const fill = active
    ? verified
      ? "var(--verified-soft)"
      : "var(--accent-soft)"
    : "var(--bg)";
  const titleFill = active
    ? verified
      ? "var(--verified)"
      : "var(--accent)"
    : "var(--text)";

  return (
    <g
      onClick={onClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onClick();
        }
      }}
      className="cursor-pointer outline-none"
    >
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx={7}
        fill={fill}
        stroke={stroke}
        strokeWidth={active ? 1.75 : 1.1}
        style={{ transition: "fill 180ms ease, stroke 180ms ease" }}
      />
      <text
        x={x + w / 2}
        y={y + h / 2 - 5}
        textAnchor="middle"
        fill={titleFill}
        fontSize="12.5"
        fontWeight="600"
        style={{ transition: "fill 180ms ease" }}
      >
        {title}
      </text>
      <text
        x={x + w / 2}
        y={y + h / 2 + 12}
        textAnchor="middle"
        fill="var(--text-muted)"
        fontSize="10.5"
        className="font-mono"
      >
        {sub}
      </text>
    </g>
  );
}

interface EdgeProps {
  d: string;
  active: boolean;
  verified?: boolean;
  markerPrefix: string;
}

function DiagramEdge({ d, active, verified, markerPrefix }: EdgeProps) {
  const activeColor = verified ? "var(--verified)" : "var(--accent)";
  return (
    <g>
      <path
        d={d}
        fill="none"
        stroke={active ? activeColor : "var(--border-strong)"}
        strokeOpacity={active ? 0.25 : 0.75}
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
        markerEnd={
          active
            ? verified
              ? `url(#${markerPrefix}-verified)`
              : `url(#${markerPrefix}-active)`
            : `url(#${markerPrefix}-muted)`
        }
      />
      {active && (
        <path
          d={d}
          fill="none"
          stroke={activeColor}
          strokeWidth={1.75}
          strokeLinecap="round"
          strokeLinejoin="round"
          className="flow-edge-active"
        />
      )}
    </g>
  );
}

interface PipelineDiagramProps {
  mode: FlowMode;
  initialStep?: number;
}

export function PipelineDiagram({ mode, initialStep = 0 }: PipelineDiagramProps) {
  const [stepIdx, setStepIdx] = useState(initialStep);
  const [playing, setPlaying] = useState(true);

  const meta = FLOW_META[mode];
  const steps = meta.steps;
  const current = steps[stepIdx] ?? steps[0];
  const markerPrefix = `arrow-${mode}`;

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setStepIdx((prev) => (prev + 1) % FLOW_META[mode].steps.length);
    }, 2600);
    return () => window.clearInterval(id);
  }, [playing, mode]);

  function selectStep(idx: number) {
    setStepIdx(idx);
    setPlaying(false);
  }

  return (
    <div
      className="overflow-hidden rounded-lg border"
      style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-raised)" }}
    >
      {/* Minimal header bar */}
      <div
        className="flex items-center justify-between gap-2 border-b px-4 py-2 text-[12px]"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
      >
        <span className="font-mono font-medium" style={{ color: "var(--text-secondary)" }}>
          {meta.title}
        </span>

        <div className="flex items-center gap-3">
          <span
            className="hidden font-mono text-[11px] sm:inline"
            style={{ color: "var(--text-muted)" }}
          >
            click any node
          </span>
          <button
            type="button"
            onClick={() => setPlaying((p) => !p)}
            aria-label={playing ? `Pause ${meta.title}` : `Play ${meta.title}`}
            className="inline-flex items-center gap-1 font-mono text-[11.5px] transition-colors hover:text-[var(--text)]"
            style={{ color: "var(--text-secondary)" }}
          >
            {playing ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
            {playing ? "Pause" : "Play"}
          </button>
        </div>
      </div>

      {/* Responsive SVG Flowchart */}
      <div className="overflow-x-auto px-3 py-4 sm:px-5">
        <svg
          viewBox="0 0 760 204"
          className="mx-auto block h-auto w-full min-w-[620px]"
          role="img"
          aria-label={`RepoLens ${meta.title} flowchart`}
        >
          <defs>
            <marker
              id={`${markerPrefix}-muted`}
              viewBox="0 0 10 10"
              refX="8.5"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path
                d="M 1 1.5 L 8.5 5 L 1 8.5"
                fill="none"
                stroke="var(--border-strong)"
                strokeWidth="1.5"
              />
            </marker>
            <marker
              id={`${markerPrefix}-active`}
              viewBox="0 0 10 10"
              refX="8.5"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path
                d="M 1 1.5 L 8.5 5 L 1 8.5"
                fill="none"
                stroke="var(--accent)"
                strokeWidth="1.75"
              />
            </marker>
            <marker
              id={`${markerPrefix}-verified`}
              viewBox="0 0 10 10"
              refX="8.5"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path
                d="M 1 1.5 L 8.5 5 L 1 8.5"
                fill="none"
                stroke="var(--verified)"
                strokeWidth="1.75"
              />
            </marker>
          </defs>

          {mode === "rag" && (
            <g>
              <DiagramEdge
                d="M 116 102 L 144 102 L 144 48 L 169 48"
                active={stepIdx === 1}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 116 102 L 144 102 L 144 156 L 169 156"
                active={stepIdx === 1}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 310 48 L 338 48 L 338 102 L 361 102"
                active={stepIdx === 2}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 310 156 L 338 156 L 338 102 L 361 102"
                active={stepIdx === 2}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 470 102 L 493 102"
                active={stepIdx === 3}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 602 102 L 625 102"
                active={stepIdx === 4}
                verified
                markerPrefix={markerPrefix}
              />

              <DiagramNode
                x={12}
                y={76}
                w={104}
                h={52}
                title="Question"
                sub="plain English"
                active={stepIdx === 0}
                onClick={() => selectStep(0)}
              />
              <DiagramNode
                x={172}
                y={22}
                w={138}
                h={52}
                title="Vector search"
                sub="pgvector HNSW"
                active={stepIdx === 1}
                onClick={() => selectStep(1)}
              />
              <DiagramNode
                x={172}
                y={130}
                w={138}
                h={52}
                title="Keyword search"
                sub="split identifiers"
                active={stepIdx === 1}
                onClick={() => selectStep(1)}
              />
              <DiagramNode
                x={364}
                y={76}
                w={106}
                h={52}
                title="RRF merge"
                sub="1 / (60 + rank)"
                active={stepIdx === 2}
                onClick={() => selectStep(2)}
              />
              <DiagramNode
                x={496}
                y={76}
                w={106}
                h={52}
                title="LLM"
                sub="top 8 + map"
                active={stepIdx === 3}
                onClick={() => selectStep(3)}
              />
              <DiagramNode
                x={628}
                y={76}
                w={120}
                h={52}
                title="Verify"
                sub="[path:lines] ✓"
                active={stepIdx === 4}
                verified
                onClick={() => selectStep(4)}
              />
            </g>
          )}

          {mode === "indexing" && (
            <g>
              <DiagramEdge
                d="M 124 102 L 149 102"
                active={stepIdx === 1}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 260 102 L 285 102"
                active={stepIdx === 2}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 410 102 L 435 102"
                active={stepIdx === 3}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 554 102 L 579 102"
                active={stepIdx === 4}
                verified
                markerPrefix={markerPrefix}
              />

              <DiagramNode
                x={12}
                y={76}
                w={112}
                h={52}
                title="GitHub URL"
                sub="pin commit SHA"
                active={stepIdx === 0}
                onClick={() => selectStep(0)}
              />
              <DiagramNode
                x={152}
                y={76}
                w={108}
                h={52}
                title="Filter"
                sub="skip secrets"
                active={stepIdx === 1}
                onClick={() => selectStep(1)}
              />
              <DiagramNode
                x={288}
                y={76}
                w={122}
                h={52}
                title="tree-sitter"
                sub="AST chunks"
                active={stepIdx === 2}
                onClick={() => selectStep(2)}
              />
              <DiagramNode
                x={438}
                y={76}
                w={116}
                h={52}
                title="Embed"
                sub="768d vectors"
                active={stepIdx === 3}
                onClick={() => selectStep(3)}
              />

              <g
                onClick={() => selectStep(4)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    selectStep(4);
                  }
                }}
                className="cursor-pointer outline-none"
              >
                <rect
                  x={582}
                  y={38}
                  width={166}
                  height={128}
                  rx={8}
                  fill={stepIdx === 4 ? "var(--verified-soft)" : "var(--surface)"}
                  stroke={stepIdx === 4 ? "var(--verified)" : "var(--border-strong)"}
                  strokeWidth={stepIdx === 4 ? 1.75 : 1.1}
                  style={{ transition: "fill 180ms ease, stroke 180ms ease" }}
                />
                <text
                  x={665}
                  y={61}
                  textAnchor="middle"
                  fill={stepIdx === 4 ? "var(--verified)" : "var(--text)"}
                  fontSize="12.5"
                  fontWeight="600"
                >
                  PostgreSQL 16
                </text>
                {[
                  { y: 74, label: "files + AST chunks" },
                  { y: 102, label: "pgvector (HNSW)" },
                  { y: 130, label: "full-text (GIN)" },
                ].map((row) => (
                  <g key={row.label}>
                    <rect
                      x={596}
                      y={row.y}
                      width={138}
                      height={22}
                      rx={4}
                      fill="var(--bg)"
                      stroke="var(--border)"
                      strokeWidth={1}
                    />
                    <text
                      x={665}
                      y={row.y + 14.5}
                      textAnchor="middle"
                      fill="var(--text-secondary)"
                      fontSize="10.5"
                      className="font-mono"
                    >
                      {row.label}
                    </text>
                  </g>
                ))}
              </g>
            </g>
          )}

          {mode === "agent" && (
            <g>
              <DiagramEdge
                d="M 136 66 L 193 66"
                active={stepIdx === 1}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 304 92 L 304 134"
                active={stepIdx === 2}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 244 137 L 244 95"
                active={stepIdx === 1 || stepIdx === 2}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 352 66 L 421 66"
                active={stepIdx === 3}
                markerPrefix={markerPrefix}
              />
              <DiagramEdge
                d="M 560 66 L 609 66"
                active={stepIdx === 4}
                verified
                markerPrefix={markerPrefix}
              />

              <text
                x={234}
                y={120}
                textAnchor="end"
                fill="var(--text-muted)"
                fontSize="10.5"
                className="font-mono"
              >
                ≤12 steps
              </text>

              <DiagramNode
                x={12}
                y={40}
                w={124}
                h={52}
                title="Question"
                sub="+ repo map"
                active={stepIdx === 0}
                onClick={() => selectStep(0)}
              />
              <DiagramNode
                x={196}
                y={40}
                w={156}
                h={52}
                title="Agent LLM"
                sub="plans tool calls"
                active={stepIdx === 1}
                onClick={() => selectStep(1)}
              />
              <DiagramNode
                x={142}
                y={137}
                w={264}
                h={52}
                title="5 Read-only tools"
                sub="search · symbol · read · grep · ls"
                active={stepIdx === 2}
                onClick={() => selectStep(2)}
              />
              <DiagramNode
                x={424}
                y={40}
                w={136}
                h={52}
                title="Evidence log"
                sub="lines returned"
                active={stepIdx === 3}
                onClick={() => selectStep(3)}
              />
              <DiagramNode
                x={612}
                y={40}
                w={136}
                h={52}
                title="Verify"
                sub="[path:lines] ✓"
                active={stepIdx === 4}
                verified
                onClick={() => selectStep(4)}
              />
            </g>
          )}
        </svg>
      </div>

      {/* Live step trace footer */}
      <div
        className="border-t px-4 py-3 text-[13px]"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex flex-wrap items-baseline gap-2">
            <span
              className="font-mono text-[11.5px] font-semibold"
              style={{ color: "var(--accent)" }}
            >
              {stepIdx + 1}/{steps.length} {current.label}
            </span>
            <code
              className="rounded px-1.5 py-0.5 font-mono text-[11.5px]"
              style={{ backgroundColor: "var(--code-bg)", color: "var(--text)" }}
            >
              {current.sample}
            </code>
          </div>
          <div className="flex items-center gap-1">
            {steps.map((s, idx) => (
              <button
                key={s.id}
                type="button"
                onClick={() => selectStep(idx)}
                aria-label={`Step ${idx + 1}: ${s.label}`}
                className="h-1.5 rounded-full transition-all"
                style={{
                  width: idx === stepIdx ? "16px" : "6px",
                  backgroundColor:
                    idx === stepIdx ? "var(--accent)" : "var(--border-strong)",
                }}
              />
            ))}
          </div>
        </div>
        <p className="mt-1.5 text-[13px]" style={{ color: "var(--text-secondary)" }}>
          {current.summary}
        </p>
      </div>
    </div>
  );
}
