import { Check, AlertTriangle } from "lucide-react";

const PIPELINE_STEPS = [
  {
    step: "01",
    title: "Index at a fixed commit",
    summary:
      "Shallow-clones one pinned commit SHA, drops lockfiles, binaries, vendor folders, and secrets, then parses source files with tree-sitter into one chunk per function, class, or method.",
    detail:
      "Each chunk gets a contextual header naming the repo, path, symbol, and signature before embedding. A compact repo map is generated once and stored alongside the full file text in PostgreSQL.",
  },
  {
    step: "02",
    title: "Search by meaning and by exact name",
    summary:
      "Every question runs two searches in parallel: pgvector HNSW cosine search for concepts, and PostgreSQL full-text search with code-identifier splitting for exact symbols.",
    detail:
      "Reciprocal Rank Fusion merges the two ranked lists by position using 1 / (60 + rank), so a chunk ranked well by both rises to the top without normalizing incompatible scores. An optional cross-encoder reranks the top 40.",
  },
  {
    step: "03",
    title: "Answer only from retrieved code",
    summary:
      "The top 8 chunks are formatted with explicit line numbers and paired with the repo map. Gemini 3.1 Flash Lite (or Claude) streams an answer that must cite every factual claim.",
    detail:
      "Repository content is wrapped in data tags and treated as untrusted input—never as instructions—so prompt injections inside files cannot hijack the model.",
  },
  {
    step: "04",
    title: "Verify every citation in code",
    summary:
      "After generation, every [path:start-end] reference is parsed and verified against the file line counts and the exact line ranges the model was actually shown.",
    detail:
      "Valid citations become GitHub permalinks pinned to the indexed commit SHA. Any citation to an unseen line or invented file is flagged as unverified.",
  },
];

export function HowItWorks() {
  return (
    <section
      id="how-it-works"
      className="scroll-mt-20 border-t py-16 sm:py-20"
      style={{ borderColor: "var(--border)" }}
    >
      <div className="max-w-2xl">
        <p
          className="font-mono text-[12px] uppercase tracking-wider"
          style={{ color: "var(--accent)" }}
        >
          How it works
        </p>
        <h2 className="mt-2 text-[26px] font-semibold tracking-[-0.025em] sm:text-[30px]">
          Grounded in the repository at a single commit—not model memory.
        </h2>
        <p
          className="mt-3 text-[15px] leading-[1.65]"
          style={{ color: "var(--text-secondary)" }}
        >
          General chatbots answer questions about popular libraries from stale training data and
          cannot show their work. RepoLens reads the actual files at one commit SHA, retrieves the
          narrowest code units, and checks every citation in code.
        </p>
      </div>

      {/* Architecture schematic */}
      <div
        className="mt-8 overflow-x-auto rounded-xl border p-4 sm:p-6"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
      >
        <div className="min-w-[640px] space-y-4 font-mono text-[12px]">
          <div>
            <div
              className="mb-2 text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              Indexing pipeline (background worker)
            </div>
            <div className="flex items-center gap-2">
              {[
                "GitHub URL",
                "Pin commit SHA",
                "Filter secrets & noise",
                "tree-sitter AST chunks",
                "Embed (768d)",
                "Postgres + pgvector + GIN",
              ].map((node, i, arr) => (
                <div key={node} className="flex items-center gap-2">
                  <span
                    className="whitespace-nowrap rounded-md border px-2.5 py-1.5"
                    style={{
                      borderColor:
                        i === arr.length - 1 ? "var(--accent-border)" : "var(--border)",
                      backgroundColor:
                        i === arr.length - 1 ? "var(--accent-soft)" : "var(--bg)",
                      color: i === arr.length - 1 ? "var(--accent)" : "var(--text)",
                    }}
                  >
                    {node}
                  </span>
                  {i < arr.length - 1 && (
                    <span style={{ color: "var(--text-muted)" }}>&rarr;</span>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div
            className="border-t pt-4"
            style={{ borderColor: "var(--border)" }}
          >
            <div
              className="mb-2 text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              Query pipeline (RAG mode)
            </div>
            <div className="flex items-center gap-2">
              {[
                "Question",
                "Vector (top 40) + Keyword (top 40)",
                "RRF merge",
                "Optional rerank",
                "Top 8 + repo map → LLM",
                "Validate [path:lines]",
              ].map((node, i, arr) => (
                <div key={node} className="flex items-center gap-2">
                  <span
                    className="whitespace-nowrap rounded-md border px-2.5 py-1.5"
                    style={{
                      borderColor:
                        i === arr.length - 1 ? "var(--verified-border)" : "var(--border)",
                      backgroundColor:
                        i === arr.length - 1 ? "var(--verified-soft)" : "var(--bg)",
                      color: i === arr.length - 1 ? "var(--verified)" : "var(--text)",
                    }}
                  >
                    {node}
                  </span>
                  {i < arr.length - 1 && (
                    <span style={{ color: "var(--text-muted)" }}>&rarr;</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* 4 clear steps */}
      <div className="mt-10 grid gap-6 md:grid-cols-2">
        {PIPELINE_STEPS.map((item) => (
          <div
            key={item.step}
            className="rounded-xl border p-5"
            style={{
              borderColor: "var(--border)",
              backgroundColor: "var(--surface-raised)",
            }}
          >
            <div
              className="font-mono text-[12px]"
              style={{ color: "var(--accent)" }}
            >
              {item.step}
            </div>
            <h3 className="mt-1.5 text-[16px] font-semibold tracking-tight">
              {item.title}
            </h3>
            <p
              className="mt-2 text-[14px] leading-[1.6]"
              style={{ color: "var(--text)" }}
            >
              {item.summary}
            </p>
            <p
              className="mt-2 text-[13px] leading-[1.6]"
              style={{ color: "var(--text-secondary)" }}
            >
              {item.detail}
            </p>
          </div>
        ))}
      </div>

      {/* Concrete technical details: Tokenizer & Citation verification */}
      <div className="mt-6 grid gap-6 md:grid-cols-2">
        <div
          className="rounded-xl border p-5"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
        >
          <div className="text-[13px] font-semibold">
            Why code-aware tokenization matters
          </div>
          <p
            className="mt-1.5 text-[13px] leading-relaxed"
            style={{ color: "var(--text-secondary)" }}
          >
            Standard full-text search treats <code>getUserById</code> as one opaque word.
            RepoLens emits both the joined identifier and its split parts, with 3× weight on file
            paths, symbol names, and signatures.
          </p>
          <div
            className="mt-3 rounded-lg border p-3 font-mono text-[12px] leading-[1.6]"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
          >
            <div>
              <span style={{ color: "var(--text-muted)" }}>input: </span>
              <code>getUserById</code>
            </div>
            <div>
              <span style={{ color: "var(--text-muted)" }}>index: </span>
              <span style={{ color: "var(--accent)" }}>
                getuserbyid · get · user · by · id
              </span>
            </div>
            <div className="mt-1.5">
              <span style={{ color: "var(--text-muted)" }}>fusion: </span>
              <code>score = &Sigma; 1 / (60 + rank)</code>
            </div>
          </div>
        </div>

        <div
          className="rounded-xl border p-5"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
        >
          <div className="text-[13px] font-semibold">
            Citations are checked, never trusted blindly
          </div>
          <p
            className="mt-1.5 text-[13px] leading-relaxed"
            style={{ color: "var(--text-secondary)" }}
          >
            Every bracketed reference is checked against the lines the model actually received.
            Valid ranges link to the pinned commit; hallucinations are flagged in the UI.
          </p>
          <div
            className="mt-3 space-y-2 rounded-lg border p-3 text-[12.5px]"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span
                className="inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11.5px]"
                style={{
                  backgroundColor: "var(--accent-soft)",
                  borderColor: "var(--accent-border)",
                  color: "var(--accent)",
                }}
              >
                <Check className="h-3 w-3" style={{ color: "var(--verified)" }} />
                src/repolens/retrieval/fusion.py:22-33
              </span>
              <span className="font-mono text-[11px]" style={{ color: "var(--verified)" }}>
                overlaps evidence &rarr; GitHub permalink
              </span>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span
                className="inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11.5px] line-through decoration-dotted"
                style={{
                  backgroundColor: "var(--warn-soft)",
                  borderColor: "var(--warn-border)",
                  color: "var(--warn)",
                }}
              >
                <AlertTriangle className="h-3 w-3" />
                src/repolens/auth.py:12-40
              </span>
              <span className="font-mono text-[11px]" style={{ color: "var(--warn)" }}>
                not_in_evidence &rarr; flagged
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
