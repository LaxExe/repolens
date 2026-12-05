"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ExternalLink, Loader2, X } from "lucide-react";
import type { IndexedRepo, RetrievedChunk, ValidatedCitation } from "@/lib/types";
import { MarkdownAnswer } from "./MarkdownAnswer";

interface ExampleRepo {
  slug: string;
  url: string;
  questions: string[];
}

const EXAMPLE_REPOS: ExampleRepo[] = [
  {
    slug: "LaxExe/repolens",
    url: "https://github.com/LaxExe/repolens",
    questions: [
      "How does Reciprocal Rank Fusion merge results?",
      "How are citations validated against evidence?",
      "How does tokenize.py split camelCase and snake_case identifiers?",
      "How does file_filter.py skip binaries and secrets?",
      "How are per-IP rate limits and daily spend caps enforced?",
    ],
  },
  {
    slug: "psf/requests",
    url: "https://github.com/psf/requests",
    questions: [
      "How does Session.send choose a transport adapter?",
      "Where are cookies attached to outgoing requests?",
      "How are HTTP redirects and redirect loops handled?",
      "How does PreparedRequest prepare headers and auth?",
      "Where are connection pool retries configured?",
    ],
  },
  {
    slug: "pallets/click",
    url: "https://github.com/pallets/click",
    questions: [
      "How does Command.parse_args parse options and arguments?",
      "How are environment variables resolved for options?",
      "How is command help text formatted?",
      "How does Group resolve and invoke subcommands?",
      "How does shell completion generate suggestions?",
    ],
  },
  {
    slug: "pallets/flask",
    url: "https://github.com/pallets/flask",
    questions: [
      "How does Flask dispatch an incoming WSGI request?",
      "How does make_response convert a view return value?",
      "How are Blueprint routes registered onto the app?",
      "Where are error handlers matched and invoked?",
      "How does Config load settings from files and environment?",
    ],
  },
  {
    slug: "expressjs/express",
    url: "https://github.com/expressjs/express",
    questions: [
      "How does app.use mount middleware and sub-apps?",
      "How does res.send set Content-Type and ETags?",
      "How does req.accepts negotiate content types?",
      "Where does Express handle default route errors?",
      "How does res.redirect build the Location header?",
    ],
  },
];

interface QuickTrial {
  label: string;
  url: string;
  question: string;
}

const QUICK_TRIALS: QuickTrial[] = [
  {
    label: "repolens: RRF fusion",
    url: "https://github.com/LaxExe/repolens",
    question: "How does Reciprocal Rank Fusion merge results?",
  },
  {
    label: "repolens: citation checker",
    url: "https://github.com/LaxExe/repolens",
    question: "How are citations validated against evidence?",
  },
  {
    label: "requests: transport adapters",
    url: "https://github.com/psf/requests",
    question: "How does Session.send choose a transport adapter?",
  },
  {
    label: "flask: request dispatch",
    url: "https://github.com/pallets/flask",
    question: "How does Flask dispatch an incoming WSGI request?",
  },
  {
    label: "express: res.send & ETags",
    url: "https://github.com/expressjs/express",
    question: "How does res.send set Content-Type and ETags?",
  },
  {
    label: "click: parse_args",
    url: "https://github.com/pallets/click",
    question: "How does Command.parse_args parse options and arguments?",
  },
];

const DEFAULT_QUESTIONS = [
  "What are the main modules and how do they connect?",
  "Where is the main entry point?",
  "How are errors handled?",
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
  const [urlInput, setUrlInput] = useState("");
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

  async function runAsk(targetRepo: IndexedRepo, q: string) {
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
    setStageLabel(effectiveMode === "answer" ? "Retrieving…" : "Searching…");

    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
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
            owner: targetRepo.owner,
            name: targetRepo.name,
            slug: targetRepo.slug,
            commitSha: targetRepo.commitSha,
            shortSha: targetRepo.shortSha,
            repoMap: targetRepo.repoMap,
            fileLineCounts: targetRepo.fileLineCounts,
            chunks: targetRepo.chunks,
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
          setStageLabel(payload.stage === "generating" ? "Answering…" : "Retrieving…");
        } else if (eventName === "sources") {
          const retrieved = (payload.chunks || []) as RetrievedChunk[];
          setSources(retrieved);
          if (retrieved.length > 0) {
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
      if (buffer.trim()) dispatch(buffer);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setAskError(err instanceof Error ? err.message : "Something went wrong.");
      }
      setStageLabel(null);
    } finally {
      setAsking(false);
    }
  }

  async function handleIndex(targetUrl?: string, autoQuestion?: string) {
    const raw = (targetUrl ?? urlInput).trim();
    if (!raw) return;

    // If the exact same repo is already loaded and a quick trial question was clicked, run it immediately.
    if (
      autoQuestion &&
      repo &&
      repo.githubUrl.toLowerCase() === raw.replace(/\.git$/, "").toLowerCase()
    ) {
      setActiveTab("ask");
      await runAsk(repo, autoQuestion);
      return;
    }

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
      const indexed = data as IndexedRepo;
      setRepo(indexed);
      setActiveTab("ask");

      if (autoQuestion) {
        setIndexing(false);
        await runAsk(indexed, autoQuestion);
        return;
      }

      const matched = EXAMPLE_REPOS.find(
        (e) => e.slug.toLowerCase() === indexed.slug.toLowerCase()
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
    await runAsk(repo, q);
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
      className="rounded-lg border"
      style={{
        borderColor: "var(--border)",
        backgroundColor: "var(--surface-raised)",
      }}
    >
      {/* URL Input */}
      <div className="p-4">
        {/* One-click zero-API-key trial searches above the URL bar */}
        <div className="mb-3 flex flex-wrap items-center gap-1.5 text-[12px]">
          <span className="mr-1 text-[var(--text-muted)]">Try without a key:</span>
          {QUICK_TRIALS.map((trial) => (
            <button
              key={trial.label}
              type="button"
              disabled={indexing || asking}
              onClick={() => handleIndex(trial.url, trial.question)}
              className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 font-mono text-[11.5px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-border)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent)] disabled:opacity-50"
            >
              {trial.label}
            </button>
          ))}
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
            className="h-10 flex-1 rounded-md border px-3 font-mono text-[13px] outline-none transition-colors focus:border-[var(--accent)]"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border)",
              color: "var(--text)",
            }}
          />
          <button
            type="submit"
            disabled={indexing || !urlInput.trim()}
            className="inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-md px-4 text-[13.5px] font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            style={{ backgroundColor: "var(--accent-solid)" }}
          >
            {indexing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {indexing ? "Indexing…" : "Open"}
          </button>
        </form>

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-[var(--text-muted)]">Repos:</span>
            {EXAMPLE_REPOS.map((ex) => {
              const isActive = repo?.slug.toLowerCase() === ex.slug.toLowerCase();
              return (
                <button
                  key={ex.slug}
                  type="button"
                  disabled={indexing}
                  onClick={() => handleIndex(ex.url)}
                  className={`font-mono text-[12px] underline underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)] ${
                    isActive
                      ? "text-[var(--accent)] decoration-[var(--accent)]"
                      : "text-[var(--text-secondary)] decoration-[var(--border-strong)]"
                  }`}
                >
                  {ex.slug}
                </button>
              );
            })}
          </div>

          {!hasServerKey && (
            <button
              type="button"
              onClick={() => setShowKeyInput((v) => !v)}
              className={`text-[12px] underline underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)] ${
                userApiKey.trim()
                  ? "text-[var(--verified)] decoration-[var(--verified)]"
                  : "text-[var(--text-muted)] decoration-[var(--border-strong)]"
              }`}
            >
              {userApiKey.trim() ? "Gemini key active" : "Add Gemini key"}
            </button>
          )}
        </div>

        {showKeyInput && !hasServerKey && (
          <div
            className="mt-3 flex flex-col gap-2 rounded-md border p-3 sm:flex-row sm:items-center"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
          >
            <input
              type="password"
              value={userApiKey}
              onChange={(e) => {
                const val = e.target.value;
                setUserApiKey(val);
                if (val.trim()) setQueryMode("answer");
              }}
              placeholder="Gemini API key (stays in browser memory, never saved)"
              className="h-8 flex-1 rounded border px-2.5 font-mono text-[12px] outline-none focus:border-[var(--accent)]"
              style={{
                borderColor: "var(--border)",
                backgroundColor: "var(--bg)",
                color: "var(--text)",
              }}
            />
            <div className="flex items-center gap-2">
              <a
                href="https://aistudio.google.com/apikey"
                target="_blank"
                rel="noopener noreferrer"
                className="text-[12px] text-[var(--accent)] underline underline-offset-4 transition-colors hover:text-[var(--accent-hover)]"
              >
                Get free key
              </a>
              <button
                type="button"
                onClick={() => setShowKeyInput(false)}
                aria-label="Close"
                style={{ color: "var(--text-muted)" }}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {indexError && (
          <p role="alert" className="mt-2.5 text-[13px]" style={{ color: "var(--danger)" }}>
            {indexError}
          </p>
        )}
      </div>

      {/* Indexed repo workspace */}
      {repo && (
        <div className="border-t" style={{ borderColor: "var(--border)" }}>
          <div
            className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 text-[12.5px]"
            style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
          >
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <a
                href={`${repo.githubUrl}/tree/${repo.commitSha}`}
                target="_blank"
                rel="noopener noreferrer"
                className="font-mono font-medium text-[var(--text)] underline decoration-transparent underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
              >
                {repo.slug}@{repo.shortSha}
              </a>
              <span style={{ color: "var(--text-muted)" }}>
                {repo.fileCount} files · {repo.chunkCount} chunks
                {repo.truncated ? " (capped at 120 files)" : ""}
              </span>
            </div>

            <div className="flex items-center gap-3 text-[12.5px]">
              <button
                type="button"
                onClick={() => setActiveTab("ask")}
                style={{
                  color: activeTab === "ask" ? "var(--text)" : "var(--text-muted)",
                  fontWeight: activeTab === "ask" ? 500 : 400,
                }}
              >
                Ask
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("map")}
                style={{
                  color: activeTab === "map" ? "var(--text)" : "var(--text-muted)",
                  fontWeight: activeTab === "map" ? 500 : 400,
                }}
              >
                Repo map
              </button>
            </div>
          </div>

          {activeTab === "map" ? (
            <div className="p-4">
              <pre
                className="max-h-[380px] overflow-auto rounded-md border p-3.5 font-mono text-[12px] leading-[1.6]"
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
            <div className="p-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleAsk();
                }}
                className="space-y-2.5"
              >
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    maxLength={1000}
                    placeholder="Ask a question about this codebase…"
                    aria-label="Question"
                    className="h-10 flex-1 rounded-md border px-3 text-[14px] outline-none transition-colors focus:border-[var(--accent)]"
                    style={{
                      backgroundColor: "var(--bg)",
                      borderColor: "var(--border)",
                      color: "var(--text)",
                    }}
                  />
                  <button
                    type="submit"
                    disabled={asking || !question.trim()}
                    className="inline-flex h-10 shrink-0 items-center justify-center rounded-md px-4 text-[13.5px] font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                    style={{ backgroundColor: "var(--accent-solid)" }}
                  >
                    {asking
                      ? stageLabel || "Running…"
                      : queryMode === "answer" && canAnswerWithAI
                        ? "Ask"
                        : "Search"}
                  </button>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="flex flex-wrap gap-x-3 gap-y-1">
                    {suggestedQuestions.map((sq) => (
                      <button
                        key={sq}
                        type="button"
                        onClick={() => handleAsk(sq)}
                        className="text-left text-[var(--text-secondary)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
                      >
                        {sq}
                      </button>
                    ))}
                  </div>

                  {canAnswerWithAI && (
                    <div className="flex shrink-0 items-center gap-2 font-mono text-[11.5px]">
                      <button
                        type="button"
                        onClick={() => setQueryMode("answer")}
                        style={{
                          color: queryMode === "answer" ? "var(--accent)" : "var(--text-muted)",
                        }}
                      >
                        AI answer
                      </button>
                      <span style={{ color: "var(--border-strong)" }}>/</span>
                      <button
                        type="button"
                        onClick={() => setQueryMode("search")}
                        style={{
                          color: queryMode === "search" ? "var(--accent)" : "var(--text-muted)",
                        }}
                      >
                        Search only
                      </button>
                    </div>
                  )}
                </div>
              </form>

              {askError && (
                <p role="alert" className="mt-3 text-[13px]" style={{ color: "var(--danger)" }}>
                  {askError}
                </p>
              )}

              {answerText && (
                <div
                  className="mt-4 rounded-md border p-4"
                  style={{ borderColor: "var(--border)", backgroundColor: "var(--bg)" }}
                >
                  <MarkdownAnswer
                    text={answerText}
                    citations={citations}
                    onSelectCitation={handleSelectCitation}
                  />
                  {meta && (
                    <div
                      className="mt-3 flex flex-wrap items-center gap-2 border-t pt-2.5 font-mono text-[11.5px]"
                      style={{ borderColor: "var(--border)", color: "var(--text-muted)" }}
                    >
                      <span
                        className="inline-flex items-center gap-1"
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
                      <span>{(meta.totalMs / 1000).toFixed(2)}s</span>
                      {meta.model && (
                        <>
                          <span>·</span>
                          <span>{meta.model}</span>
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}

              {sources.length > 0 && (
                <div className="mt-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                    <span style={{ color: "var(--text-muted)" }}>
                      Top {sources.length} matches
                      {meta ? ` (${meta.totalMs} ms)` : ""}
                    </span>
                    {meta?.mode === "search" && !canAnswerWithAI && (
                      <button
                        type="button"
                        onClick={() => setShowKeyInput(true)}
                        className="text-[var(--accent)] underline underline-offset-4 transition-colors hover:text-[var(--accent-hover)]"
                      >
                        Add a Gemini key for full cited answers
                      </button>
                    )}
                  </div>

                  <div className="grid gap-3 md:grid-cols-12">
                    <div className="space-y-1 md:col-span-5">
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
                            className="flex w-full items-baseline justify-between gap-2 rounded-md border px-2.5 py-1.5 text-left transition-colors"
                            style={{
                              borderColor: selected ? "var(--accent-border)" : "var(--border)",
                              backgroundColor: selected ? "var(--accent-soft)" : "var(--bg)",
                            }}
                          >
                            <div className="min-w-0">
                              <div
                                className="truncate font-mono text-[11.5px]"
                                style={{ color: selected ? "var(--accent)" : "var(--text)" }}
                              >
                                {chunk.path}:{chunk.startLine}-{chunk.endLine}
                              </div>
                              <div
                                className="truncate font-mono text-[10.5px]"
                                style={{ color: "var(--text-muted)" }}
                              >
                                {chunk.symbolName || `rank #${idx + 1}`}
                              </div>
                            </div>
                            <span
                              className="shrink-0 font-mono text-[10.5px]"
                              style={{ color: "var(--text-muted)" }}
                            >
                              #{idx + 1}
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    <div className="md:col-span-7">
                      {inspectedChunk && (
                        <div
                          className="overflow-hidden rounded-md border"
                          style={{
                            borderColor: "var(--border)",
                            backgroundColor: "var(--code-bg)",
                          }}
                        >
                          <div
                            className="flex items-center justify-between gap-2 border-b px-3 py-1.5 text-[11.5px]"
                            style={{
                              borderColor: "var(--border)",
                              backgroundColor: "var(--surface)",
                            }}
                          >
                            <span className="truncate font-mono">
                              {inspectedChunk.path}:{inspectedChunk.startLine}-
                              {inspectedChunk.endLine}
                            </span>
                            <a
                              href={inspectedChunk.githubUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex shrink-0 items-center gap-1 text-[var(--accent)] underline decoration-transparent underline-offset-4 transition-colors hover:text-[var(--accent-hover)] hover:decoration-[var(--accent-hover)]"
                            >
                              GitHub
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          </div>
                          <div className="max-h-[300px] overflow-auto p-3 font-mono text-[11.5px] leading-[1.55]">
                            {inspectedChunk.content.split("\n").map((line, i) => {
                              const lineNum = inspectedChunk.startLine + i;
                              const isHighlighted =
                                highlightLines !== null &&
                                lineNum >= highlightLines.start &&
                                lineNum <= highlightLines.end;
                              return (
                                <div
                                  key={lineNum}
                                  className="flex gap-3 px-1"
                                  style={{
                                    backgroundColor: isHighlighted
                                      ? "var(--accent-soft)"
                                      : "transparent",
                                  }}
                                >
                                  <span
                                    className="w-8 shrink-0 select-none text-right"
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
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
