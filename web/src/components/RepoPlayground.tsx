"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  ExternalLink,
  FileCode2,
  FolderTree,
  GitCommitHorizontal,
  KeyRound,
  Loader2,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import type { IndexedRepo, RetrievedChunk, ValidatedCitation } from "@/lib/types";
import { MarkdownAnswer } from "./MarkdownAnswer";

interface ExampleRepo {
  slug: string;
  url: string;
  label: string;
  questions: string[];
}

const EXAMPLE_REPOS: ExampleRepo[] = [
  {
    slug: "LaxExe/repolens",
    url: "https://github.com/LaxExe/repolens",
    label: "LaxExe/repolens",
    questions: [
      "How does Reciprocal Rank Fusion merge vector and keyword results?",
      "How are citations parsed and validated against retrieved evidence?",
      "How does tokenize.py split camelCase and snake_case identifiers?",
    ],
  },
  {
    slug: "psf/requests",
    url: "https://github.com/psf/requests",
    label: "psf/requests",
    questions: [
      "How does Session.send choose which transport adapter handles a URL?",
      "Where are cookies attached to outgoing prepared requests?",
      "How does Requests handle HTTP redirects and loop detection?",
    ],
  },
  {
    slug: "pallets/click",
    url: "https://github.com/pallets/click",
    label: "pallets/click",
    questions: [
      "How does Command.parse_args parse CLI options and arguments?",
      "How are environment variables resolved for options?",
      "How does Click format help output for commands and groups?",
    ],
  },
];

const DEFAULT_QUESTIONS = [
  "Give an overview of the main modules and how they fit together.",
  "Where is the main entry point and how are requests or inputs handled?",
  "How are errors handled and surfaced to the caller?",
];

interface AskMeta {
  mode: "answer" | "search";
  validCitations: number;
  totalCitations: number;
  totalMs: number;
  usedVectors: boolean;
  model: string | null;
}

export function RepoPlayground() {
  const [urlInput, setUrlInput] = useState("https://github.com/LaxExe/repolens");
  const [repo, setRepo] = useState<IndexedRepo | null>(null);
  const [indexing, setIndexing] = useState(false);
  const [indexError, setIndexError] = useState<string | null>(null);

  const [hasServerKey, setHasServerKey] = useState<boolean | null>(null);
  const [userApiKey, setUserApiKey] = useState("");
  const [showKeyInput, setShowKeyInput] = useState(false);

  const [activeTab, setActiveTab] = useState<"ask" | "map">("ask");
  const [queryMode, setQueryMode] = useState<"answer" | "search">("search");
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [stageLabel, setStageLabel] = useState<string | null>(null);
  const [askError, setAskError] = useState<string | null>(null);

  const [answerText, setAnswerText] = useState("");
  const [citations, setCitations] = useState<ValidatedCitation[]>([]);
  const [sources, setSources] = useState<RetrievedChunk[]>([]);
  const [meta, setMeta] = useState<AskMeta | null>(null);
  const [sourcesExpanded, setSourcesExpanded] = useState(true);
  const [inspectedChunk, setInspectedChunk] = useState<RetrievedChunk | null>(null);
  const [highlightLines, setHighlightLines] = useState<{ start: number; end: number } | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetch("/api/config")
      .then((r) => r.json())
      .then((data: { hasServerKey?: boolean }) => {
        const hasKey = Boolean(data.hasServerKey);
        setHasServerKey(hasKey);
        setQueryMode(hasKey ? "answer" : "search");
      })
      .catch(() => {
        setHasServerKey(false);
        setQueryMode("search");
      });
  }, []);

  const canAnswerWithAI = Boolean(hasServerKey || userApiKey.trim());

  const suggestedQuestions =
    EXAMPLE_REPOS.find((e) => e.slug.toLowerCase() === repo?.slug.toLowerCase())
      ?.questions ?? DEFAULT_QUESTIONS;

  async function handleIndex(targetUrl?: string) {
    const raw = (targetUrl ?? urlInput).trim();
    if (!raw) return;

    abortRef.current?.abort();
    setUrlInput(raw);
    setIndexing(true);
    setIndexError(null);
    setAskError(null);
    setAnswerText("");
    setCitations([]);
    setSources([]);
    setMeta(null);
    setInspectedChunk(null);
    setHighlightLines(null);

    try {
      const res = await fetch("/api/index", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: raw }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || `Indexing failed (${res.status})`);
      }
      setRepo(data as IndexedRepo);
      setActiveTab("ask");
      const matched = EXAMPLE_REPOS.find(
        (e) => e.slug.toLowerCase() === (data as IndexedRepo).slug.toLowerCase()
      );
      setQuestion(matched ? matched.questions[0] : DEFAULT_QUESTIONS[0]);
    } catch (err) {
      setIndexError(err instanceof Error ? err.message : "Could not index repository.");
    } finally {
      setIndexing(false);
    }
  }

  async function handleAsk(overrideQuestion?: string) {
    if (!repo) return;
    const q = (overrideQuestion ?? question).trim();
    if (!q) return;

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setQuestion(q);
    setAsking(true);
    setAskError(null);
    setAnswerText("");
    setCitations([]);
    setSources([]);
    setMeta(null);
    setInspectedChunk(null);
    setHighlightLines(null);

    const effectiveMode: "answer" | "search" =
      queryMode === "answer" && canAnswerWithAI ? "answer" : "search";
    setStageLabel(
      effectiveMode === "answer"
        ? "Retrieving relevant code chunks..."
        : "Searching indexed chunks..."
    );

    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (userApiKey.trim()) {
        headers["x-gemini-api-key"] = userApiKey.trim();
      }

      const res = await fetch("/api/ask", {
        method: "POST",
        headers,
        signal: controller.signal,
        body: JSON.stringify({
          question: q,
          mode: effectiveMode,
          repo: {
            owner: repo.owner,
            name: repo.name,
            slug: repo.slug,
            commitSha: repo.commitSha,
            shortSha: repo.shortSha,
            repoMap: repo.repoMap,
            fileLineCounts: repo.fileLineCounts,
            chunks: repo.chunks,
          },
        }),
      });

      if (!res.ok || !res.body) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.error || `Request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      const dispatch = (block: string) => {
        let eventName = "message";
        const dataLines: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
        }
        if (dataLines.length === 0) return;
        const payload = JSON.parse(dataLines.join("\n"));

        if (eventName === "stage") {
          setStageLabel(payload.label || payload.stage);
        } else if (eventName === "sources") {
          const retrieved = (payload.chunks || []) as RetrievedChunk[];
          setSources(retrieved);
          setSourcesExpanded(effectiveMode === "search");
          if (effectiveMode === "search" && retrieved.length > 0) {
            setInspectedChunk(retrieved[0]);
            setHighlightLines(null);
          }
        } else if (eventName === "token") {
          setAnswerText((prev) => prev + (payload.text || ""));
        } else if (eventName === "done") {
          setStageLabel(null);
          const validated = (payload.citations || []) as ValidatedCitation[];
          setCitations(validated);
          setMeta({
            mode: payload.mode,
            validCitations: payload.validCitations ?? 0,
            totalCitations: validated.length,
            totalMs: payload.totalMs ?? 0,
            usedVectors: Boolean(payload.usedVectors),
            model: payload.model ?? null,
          });
        } else if (eventName === "error") {
          throw new Error(payload.message || "Error generating answer.");
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let splitIdx: number;
        while ((splitIdx = buffer.indexOf("\n\n")) >= 0) {
          dispatch(buffer.slice(0, splitIdx));
          buffer = buffer.slice(splitIdx + 2);
        }
      }
      if (buffer.trim()) {
        dispatch(buffer);
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setAskError(err instanceof Error ? err.message : "Something went wrong.");
      }
      setStageLabel(null);
    } finally {
      setAsking(false);
    }
  }

  function handleSelectCitation(citation: ValidatedCitation) {
    const match = sources.find(
      (s) =>
        s.path === citation.path &&
        s.startLine <= citation.endLine &&
        citation.startLine <= s.endLine
    );
    if (match) {
      setInspectedChunk(match);
      setHighlightLines({ start: citation.startLine, end: citation.endLine });
    } else if (citation.url) {
      window.open(citation.url, "_blank", "noopener,noreferrer");
    }
  }

  return (
    <div
      className="overflow-hidden rounded-xl border"
      style={{
        borderColor: "var(--border)",
        backgroundColor: "var(--surface-raised)",
      }}
    >
      {/* Top bar: URL form */}
      <div
        className="border-b p-4 sm:p-5"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[12.5px] font-medium" style={{ color: "var(--text-secondary)" }}>
            <Code2 className="h-3.5 w-3.5" style={{ color: "var(--accent)" }} />
            <span>Browser Playground</span>
            <span style={{ color: "var(--border-strong)" }}>/</span>
            <span className="font-mono text-[12px]" style={{ color: "var(--text-muted)" }}>
              small public GitHub repos (up to 120 files)
            </span>
          </div>

          {!hasServerKey && (
            <button
              type="button"
              onClick={() => setShowKeyInput((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[12px] font-medium transition-colors hover:bg-[var(--bg)]"
              style={{
                borderColor: userApiKey.trim() ? "var(--verified-border)" : "var(--border)",
                color: userApiKey.trim() ? "var(--verified)" : "var(--text-secondary)",
                backgroundColor: userApiKey.trim() ? "var(--verified-soft)" : "transparent",
              }}
            >
              <KeyRound className="h-3 w-3" />
              {userApiKey.trim() ? "Gemini key active" : "Add Gemini key for AI answers"}
            </button>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleIndex();
          }}
          className="flex flex-col gap-2 sm:flex-row"
        >
          <input
            type="text"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="https://github.com/owner/repo"
            aria-label="GitHub repository URL"
            spellCheck={false}
            className="h-10 flex-1 rounded-lg border px-3.5 font-mono text-[13px] outline-none transition-colors focus:border-[var(--accent)]"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border)",
              color: "var(--text)",
            }}
          />
          <button
            type="submit"
            disabled={indexing || !urlInput.trim()}
            className="inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg px-4 text-[13.5px] font-medium text-white transition-colors disabled:opacity-60"
            style={{ backgroundColor: "var(--accent-solid)" }}
          >
            {indexing ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Indexing…
              </>
            ) : (
              <>
                Index repo
                <ArrowRight className="h-3.5 w-3.5" />
              </>
            )}
          </button>
        </form>

        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[12px]">
          <span style={{ color: "var(--text-muted)" }}>Examples:</span>
          {EXAMPLE_REPOS.map((ex) => {
            const active = repo?.slug.toLowerCase() === ex.slug.toLowerCase();
            return (
              <button
                key={ex.slug}
                type="button"
                disabled={indexing}
                onClick={() => handleIndex(ex.url)}
                className="rounded-md border px-2 py-0.5 font-mono text-[11.5px] transition-colors hover:border-[var(--border-strong)]"
                style={{
                  borderColor: active ? "var(--accent-border)" : "var(--border)",
                  backgroundColor: active ? "var(--accent-soft)" : "var(--bg)",
                  color: active ? "var(--accent)" : "var(--text-secondary)",
                }}
              >
                {ex.label}
              </button>
            );
          })}
        </div>

        {/* Optional BYOK Gemini key panel when server has no key configured */}
        {showKeyInput && !hasServerKey && (
          <div
            className="mt-3 rounded-lg border p-3 text-[12.5px]"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
          >
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="font-medium" style={{ color: "var(--text)" }}>
                Optional Gemini API Key (stays in your browser session only)
              </span>
              <button
                type="button"
                onClick={() => setShowKeyInput(false)}
                aria-label="Close API key panel"
                style={{ color: "var(--text-muted)" }}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="password"
                value={userApiKey}
                onChange={(e) => {
                  const val = e.target.value;
                  setUserApiKey(val);
                  if (val.trim()) setQueryMode("answer");
                }}
                placeholder="AIza..."
                className="h-9 flex-1 rounded-md border px-3 font-mono text-[12px] outline-none focus:border-[var(--accent)]"
                style={{
                  borderColor: "var(--border)",
                  backgroundColor: "var(--surface)",
                  color: "var(--text)",
                }}
              />
              {userApiKey && (
                <button
                  type="button"
                  onClick={() => {
                    setUserApiKey("");
                    setQueryMode("search");
                  }}
                  className="h-9 rounded-md border px-3 text-[12px]"
                  style={{ borderColor: "var(--border)", color: "var(--text-secondary)" }}
                >
                  Clear
                </button>
              )}
            </div>
            <p className="mt-1.5 text-[11.5px]" style={{ color: "var(--text-muted)" }}>
              Sent only in the request header to stream answers from{" "}
              <code>gemini-3.1-flash-lite</code> + hybrid embeddings. Never stored on the server.
              Get a free key at{" "}
              <a
                href="https://aistudio.google.com/apikey"
                target="_blank"
                rel="noopener noreferrer"
                className="underline"
                style={{ color: "var(--accent)" }}
              >
                Google AI Studio
              </a>
              .
            </p>
          </div>
        )}

        {indexError && (
          <div
            role="alert"
            className="mt-3 rounded-lg border px-3 py-2 text-[13px]"
            style={{
              backgroundColor: "var(--danger-soft)",
              borderColor: "var(--danger-border)",
              color: "var(--danger)",
            }}
          >
            {indexError}
          </div>
        )}
      </div>

      {/* Main playground body */}
      {!repo ? (
        <div className="p-6 sm:p-8">
          <div className="grid gap-6 sm:grid-cols-3">
            <div>
              <div
                className="mb-1 font-mono text-[11px] uppercase tracking-wider"
                style={{ color: "var(--text-muted)" }}
              >
                01 / Index
              </div>
              <p className="text-[13.5px] leading-relaxed" style={{ color: "var(--text-secondary)" }}>
                Resolves the default branch commit SHA, filters binaries and secrets, and chunks code
                at function, class, and heading boundaries.
              </p>
            </div>
            <div>
              <div
                className="mb-1 font-mono text-[11px] uppercase tracking-wider"
                style={{ color: "var(--text-muted)" }}
              >
                02 / Retrieve
              </div>
              <p className="text-[13.5px] leading-relaxed" style={{ color: "var(--text-secondary)" }}>
                Splits code identifiers (<code>getUserById</code> &rarr;{" "}
                <code>get user by id</code>) for BM25 keyword search and merges with vector search
                via Reciprocal Rank Fusion.
              </p>
            </div>
            <div>
              <div
                className="mb-1 font-mono text-[11px] uppercase tracking-wider"
                style={{ color: "var(--text-muted)" }}
              >
                03 / Verify
              </div>
              <p className="text-[13.5px] leading-relaxed" style={{ color: "var(--text-secondary)" }}>
                Every <code>[path:start-end]</code> citation is checked in code against the chunks
                actually retrieved and linked to that exact commit.
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div>
          {/* Indexed repo status strip */}
          <div
            className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3 text-[12.5px] sm:px-5"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
          >
            <div className="flex flex-wrap items-center gap-2.5">
              <a
                href={`${repo.githubUrl}/tree/${repo.commitSha}`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 font-mono font-medium hover:underline"
                style={{ color: "var(--text)" }}
              >
                {repo.slug}
                <ExternalLink className="h-3 w-3" style={{ color: "var(--text-muted)" }} />
              </a>
              <span
                className="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11.5px]"
                style={{
                  borderColor: "var(--border)",
                  backgroundColor: "var(--surface)",
                  color: "var(--text-secondary)",
                }}
              >
                <GitCommitHorizontal className="h-3 w-3" />
                {repo.shortSha}
              </span>
              <span style={{ color: "var(--text-muted)" }}>
                {repo.fileCount} files · {repo.chunkCount} chunks ·{" "}
                {repo.totalLines.toLocaleString()} lines
              </span>
              {repo.truncated && (
                <span
                  className="rounded border px-1.5 py-0.5 text-[11px]"
                  style={{
                    borderColor: "var(--warn-border)",
                    backgroundColor: "var(--warn-soft)",
                    color: "var(--warn)",
                  }}
                  title={`${repo.skippedFiles} lower-priority files skipped to stay within browser limits. Use the CLI for full repos.`}
                >
                  capped at {repo.fileCount} priority files
                </span>
              )}
            </div>

            <div
              className="inline-flex rounded-md border p-0.5 text-[12px]"
              style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
            >
              <button
                type="button"
                onClick={() => setActiveTab("ask")}
                className="inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors"
                style={{
                  backgroundColor: activeTab === "ask" ? "var(--bg)" : "transparent",
                  color: activeTab === "ask" ? "var(--text)" : "var(--text-secondary)",
                }}
              >
                <Search className="h-3 w-3" />
                Ask &amp; Search
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("map")}
                className="inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors"
                style={{
                  backgroundColor: activeTab === "map" ? "var(--bg)" : "transparent",
                  color: activeTab === "map" ? "var(--text)" : "var(--text-secondary)",
                }}
              >
                <FolderTree className="h-3 w-3" />
                Repo Map
              </button>
            </div>
          </div>

          {activeTab === "map" ? (
            <div className="p-4 sm:p-5">
              <p className="mb-3 text-[12.5px]" style={{ color: "var(--text-secondary)" }}>
                This compact structural overview is prepended to every prompt so the model knows the
                repository layout before reading individual chunks.
              </p>
              <pre
                className="max-h-[420px] overflow-auto rounded-lg border p-4 font-mono text-[12px] leading-[1.6]"
                style={{
                  backgroundColor: "var(--code-bg)",
                  borderColor: "var(--border)",
                  color: "var(--text)",
                }}
              >
                <code>{repo.repoMap}</code>
              </pre>
            </div>
          ) : (
            <div className="p-4 sm:p-5">
              {/* Ask form */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleAsk();
                }}
                className="space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[12px]">
                    <button
                      type="button"
                      onClick={() => {
                        if (canAnswerWithAI) setQueryMode("answer");
                        else setShowKeyInput(true);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-medium transition-colors"
                      style={{
                        borderColor:
                          queryMode === "answer" && canAnswerWithAI
                            ? "var(--accent-border)"
                            : "var(--border)",
                        backgroundColor:
                          queryMode === "answer" && canAnswerWithAI
                            ? "var(--accent-soft)"
                            : "transparent",
                        color:
                          queryMode === "answer" && canAnswerWithAI
                            ? "var(--accent)"
                            : "var(--text-secondary)",
                      }}
                    >
                      <Sparkles className="h-3 w-3" />
                      Cited Answer
                      {!canAnswerWithAI && (
                        <span className="text-[11px] opacity-75">(needs key)</span>
                      )}
                    </button>

                    <button
                      type="button"
                      onClick={() => setQueryMode("search")}
                      className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-medium transition-colors"
                      style={{
                        borderColor:
                          queryMode === "search" || !canAnswerWithAI
                            ? "var(--accent-border)"
                            : "var(--border)",
                        backgroundColor:
                          queryMode === "search" || !canAnswerWithAI
                            ? "var(--accent-soft)"
                            : "transparent",
                        color:
                          queryMode === "search" || !canAnswerWithAI
                            ? "var(--accent)"
                            : "var(--text-secondary)",
                      }}
                    >
                      <Search className="h-3 w-3" />
                      Code Retrieval (no key)
                    </button>
                  </div>

                  {stageLabel && (
                    <span
                      className="inline-flex items-center gap-1.5 font-mono text-[12px]"
                      style={{ color: "var(--text-muted)" }}
                    >
                      <Loader2 className="h-3 w-3 animate-spin" />
                      {stageLabel}
                    </span>
                  )}
                </div>

                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    maxLength={1000}
                    placeholder="Ask how a feature works, or search for a symbol..."
                    aria-label="Question about this repository"
                    className="h-10 flex-1 rounded-lg border px-3.5 text-[14px] outline-none transition-colors focus:border-[var(--accent)]"
                    style={{
                      backgroundColor: "var(--bg)",
                      borderColor: "var(--border)",
                      color: "var(--text)",
                    }}
                  />
                  <button
                    type="submit"
                    disabled={asking || !question.trim()}
                    className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg px-4 text-[13.5px] font-medium text-white transition-colors disabled:opacity-60"
                    style={{ backgroundColor: "var(--accent-solid)" }}
                  >
                    {asking
                      ? "Running…"
                      : queryMode === "answer" && canAnswerWithAI
                        ? "Ask"
                        : "Search"}
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {suggestedQuestions.map((sq) => (
                    <button
                      key={sq}
                      type="button"
                      onClick={() => handleAsk(sq)}
                      className="rounded-md border px-2.5 py-1 text-left text-[12px] transition-colors hover:border-[var(--border-strong)]"
                      style={{
                        borderColor: "var(--border)",
                        backgroundColor: "var(--surface)",
                        color: "var(--text-secondary)",
                      }}
                    >
                      {sq}
                    </button>
                  ))}
                </div>
              </form>

              {askError && (
                <div
                  role="alert"
                  className="mt-4 rounded-lg border px-3 py-2 text-[13px]"
                  style={{
                    backgroundColor: "var(--danger-soft)",
                    borderColor: "var(--danger-border)",
                    color: "var(--danger)",
                  }}
                >
                  {askError}
                </div>
              )}

              {/* Streamed AI Answer */}
              {answerText && (
                <div
                  className="mt-5 rounded-lg border p-4 sm:p-5"
                  style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
                >
                  <MarkdownAnswer
                    text={answerText}
                    citations={citations}
                    onSelectCitation={handleSelectCitation}
                  />

                  {meta && (
                    <div
                      className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 border-t pt-3 font-mono text-[11.5px]"
                      style={{ borderColor: "var(--border)", color: "var(--text-muted)" }}
                    >
                      <span
                        className="inline-flex items-center gap-1 font-medium"
                        style={{
                          color:
                            meta.totalCitations > 0 &&
                            meta.validCitations === meta.totalCitations
                              ? "var(--verified)"
                              : "var(--text-secondary)",
                        }}
                      >
                        <Check className="h-3 w-3" />
                        {meta.validCitations}/{meta.totalCitations} citations verified
                      </span>
                      <span>·</span>
                      <span>
                        {meta.usedVectors ? "hybrid (BM25 + embeddings + RRF)" : "BM25 identifier search"}
                      </span>
                      {meta.model && (
                        <>
                          <span>·</span>
                          <span>{meta.model}</span>
                        </>
                      )}
                      <span>·</span>
                      <span>{(meta.totalMs / 1000).toFixed(2)}s</span>
                    </div>
                  )}
                </div>
              )}

              {/* Search-only summary note */}
              {meta?.mode === "search" && sources.length > 0 && (
                <div
                  className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3.5 py-2.5 text-[12.5px]"
                  style={{
                    borderColor: "var(--border)",
                    backgroundColor: "var(--surface)",
                    color: "var(--text-secondary)",
                  }}
                >
                  <span>
                    Retrieved <strong>{sources.length}</strong> ranked chunks in{" "}
                    <span className="font-mono">{meta.totalMs} ms</span> using RepoLens&apos;s
                    code-identifier tokenizer &amp; weighted BM25. Click any chunk to inspect its
                    lines.
                  </span>
                  {!canAnswerWithAI && (
                    <button
                      type="button"
                      onClick={() => setShowKeyInput(true)}
                      className="font-medium underline"
                      style={{ color: "var(--accent)" }}
                    >
                      Add Gemini key for synthesized answers
                    </button>
                  )}
                </div>
              )}

              {/* Retrieved Sources + Inline Code Inspector */}
              {sources.length > 0 && (
                <div className="mt-4 space-y-3">
                  <button
                    type="button"
                    onClick={() => setSourcesExpanded((v) => !v)}
                    className="inline-flex items-center gap-1.5 text-[12.5px] font-medium"
                    style={{ color: "var(--text-secondary)" }}
                  >
                    {sourcesExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" />
                    )}
                    Retrieved sources ({sources.length})
                  </button>

                  {sourcesExpanded && (
                    <div className="grid gap-3 lg:grid-cols-12">
                      <div className="space-y-1.5 lg:col-span-5">
                        {sources.map((chunk, idx) => {
                          const selected = inspectedChunk?.id === chunk.id;
                          return (
                            <button
                              key={chunk.id}
                              type="button"
                              onClick={() => {
                                setInspectedChunk(chunk);
                                setHighlightLines(null);
                              }}
                              className="flex w-full items-start justify-between gap-2 rounded-lg border px-3 py-2 text-left transition-colors"
                              style={{
                                borderColor: selected
                                  ? "var(--accent-border)"
                                  : "var(--border)",
                                backgroundColor: selected
                                  ? "var(--accent-soft)"
                                  : "var(--bg)",
                              }}
                            >
                              <div className="min-w-0">
                                <div
                                  className="truncate font-mono text-[12px] font-medium"
                                  style={{
                                    color: selected ? "var(--accent)" : "var(--text)",
                                  }}
                                >
                                  {chunk.path}:{chunk.startLine}-{chunk.endLine}
                                </div>
                                <div
                                  className="mt-0.5 truncate font-mono text-[11px]"
                                  style={{ color: "var(--text-muted)" }}
                                >
                                  {chunk.symbolName || "chunk"} · rank #{idx + 1}
                                  {chunk.keywordRank ? ` · kw #${chunk.keywordRank}` : ""}
                                  {chunk.vectorRank ? ` · vec #${chunk.vectorRank}` : ""}
                                </div>
                              </div>
                              <span
                                className="shrink-0 font-mono text-[11px]"
                                style={{ color: "var(--text-muted)" }}
                              >
                                {chunk.score}
                              </span>
                            </button>
                          );
                        })}
                      </div>

                      <div className="lg:col-span-7">
                        {inspectedChunk ? (
                          <div
                            className="overflow-hidden rounded-lg border"
                            style={{
                              borderColor: "var(--border)",
                              backgroundColor: "var(--code-bg)",
                            }}
                          >
                            <div
                              className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2 text-[12px]"
                              style={{
                                borderColor: "var(--border)",
                                backgroundColor: "var(--surface)",
                              }}
                            >
                              <div className="flex items-center gap-1.5 font-mono">
                                <FileCode2
                                  className="h-3.5 w-3.5"
                                  style={{ color: "var(--accent)" }}
                                />
                                <span>
                                  {inspectedChunk.path}:{inspectedChunk.startLine}-
                                  {inspectedChunk.endLine}
                                </span>
                              </div>
                              <a
                                href={inspectedChunk.githubUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 font-medium hover:underline"
                                style={{ color: "var(--accent)" }}
                              >
                                Open on GitHub
                                <ExternalLink className="h-3 w-3" />
                              </a>
                            </div>
                            <div className="max-h-[340px] overflow-auto p-3 font-mono text-[12px] leading-[1.55]">
                              {inspectedChunk.content.split("\n").map((line, i) => {
                                const lineNum = inspectedChunk.startLine + i;
                                const isHighlighted =
                                  highlightLines !== null &&
                                  lineNum >= highlightLines.start &&
                                  lineNum <= highlightLines.end;
                                return (
                                  <div
                                    key={lineNum}
                                    className="flex gap-3 px-1.5"
                                    style={{
                                      backgroundColor: isHighlighted
                                        ? "var(--accent-soft)"
                                        : "transparent",
                                    }}
                                  >
                                    <span
                                      className="w-9 shrink-0 select-none text-right"
                                      style={{ color: "var(--text-muted)" }}
                                    >
                                      {lineNum}
                                    </span>
                                    <span className="whitespace-pre">{line || " "}</span>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        ) : (
                          <div
                            className="flex h-full min-h-[160px] items-center justify-center rounded-lg border border-dashed p-6 text-[13px]"
                            style={{
                              borderColor: "var(--border)",
                              color: "var(--text-muted)",
                            }}
                          >
                            Select a retrieved chunk or click a citation to inspect exact lines.
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
