"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";

type InstallTab = "local" | "docker" | "cli";

const COMMANDS: Record<InstallTab, { label: string; code: string }> = {
  local: {
    label: "Local",
    code: `git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env       # set GEMINI_API_KEY=...
make setup && make db-up && make db-init
make worker                # terminal 1
make dev                   # terminal 2 -> http://localhost:8000`,
  },
  docker: {
    label: "Docker",
    code: `git clone https://github.com/LaxExe/repolens.git
cd repolens
cp .env.example .env       # set GEMINI_API_KEY=...
docker compose --profile app up --build`,
  },
  cli: {
    label: "CLI",
    code: `repolens index https://github.com/psf/requests
repolens search psf/requests "where are retries configured"
repolens ask psf/requests "How does Session.send pick an adapter?"
repolens ask psf/requests "Trace requests.get()" --mode agent`,
  },
};

export function DownloadSection() {
  const [tab, setTab] = useState<InstallTab>("local");
  const [copied, setCopied] = useState(false);

  const current = COMMANDS[tab];

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(current.code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Ignore clipboard errors.
    }
  }

  return (
    <section
      id="download"
      className="scroll-mt-16 border-t py-14"
      style={{ borderColor: "var(--border)" }}
    >
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-baseline">
        <h2 className="text-[20px] font-semibold tracking-[-0.02em]">Download</h2>
        <div className="flex flex-wrap items-center gap-4 text-[13.5px]">
          <a
            href="https://github.com/LaxExe/repolens/archive/refs/heads/main.zip"
            className="font-medium text-[var(--accent)] underline underline-offset-4 transition-colors hover:text-[var(--accent-hover)]"
          >
            Download .zip
          </a>
          <a
            href="https://github.com/LaxExe/repolens/archive/refs/heads/main.tar.gz"
            className="text-[var(--text-secondary)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
          >
            .tar.gz
          </a>
          <a
            href="https://github.com/LaxExe/repolens"
            target="_blank"
            rel="noopener noreferrer"
            className="text-[var(--text-secondary)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
          >
            View on GitHub
          </a>
        </div>
      </div>

      <p
        className="mt-2.5 text-[14.5px] leading-[1.6]"
        style={{ color: "var(--text-secondary)" }}
      >
        The browser tool above handles small repos up to 120 files. Download RepoLens locally for
        repos up to 5,000 files, persistent PostgreSQL + pgvector indexing, tree-sitter parsing,
        agent mode, and evals.
      </p>

      <div
        className="mt-5 overflow-hidden rounded-lg border"
        style={{ borderColor: "var(--border)", backgroundColor: "var(--code-bg)" }}
      >
        <div
          className="flex items-center justify-between border-b px-3 py-2 text-[12.5px]"
          style={{ borderColor: "var(--border)", backgroundColor: "var(--surface)" }}
        >
          <div className="flex items-center gap-4">
            {(Object.keys(COMMANDS) as InstallTab[]).map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => {
                  setTab(key);
                  setCopied(false);
                }}
                style={{
                  color: tab === key ? "var(--text)" : "var(--text-muted)",
                  fontWeight: tab === key ? 500 : 400,
                }}
              >
                {COMMANDS[key].label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={copyCode}
            className="inline-flex items-center gap-1.5 text-[12px] transition-colors hover:text-[var(--text)]"
            style={{ color: "var(--text-secondary)" }}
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

        <pre
          className="overflow-x-auto p-4 font-mono text-[12.5px] leading-[1.65]"
          style={{ color: "var(--text)" }}
        >
          <code>{current.code}</code>
        </pre>
      </div>
    </section>
  );
}
