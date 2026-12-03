import { ArrowDown, BookOpen, Download, Github } from "lucide-react";
import { DownloadSection } from "@/components/DownloadSection";
import { HowItWorks } from "@/components/HowItWorks";
import { ModesAndArchitecture } from "@/components/ModesAndArchitecture";
import { Navbar } from "@/components/Navbar";
import { RepoPlayground } from "@/components/RepoPlayground";

const STACK_ITEMS = [
  "Python 3.12",
  "FastAPI",
  "PostgreSQL 16 + pgvector",
  "tree-sitter",
  "Gemini 3.1 Flash Lite",
  "Optional Claude & Voyage AI",
  "Docker",
  "MIT License",
];

export default function HomePage() {
  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="mx-auto max-w-[1080px] px-5 sm:px-6">
        {/* Hero */}
        <section id="try" className="scroll-mt-20 pb-16 pt-12 sm:pb-20 sm:pt-16">
          <div className="max-w-3xl">
            <div
              className="inline-flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-[11.5px]"
              style={{
                borderColor: "var(--border)",
                backgroundColor: "var(--surface)",
                color: "var(--text-secondary)",
              }}
            >
              <span>Open source · MIT</span>
              <span style={{ color: "var(--border-strong)" }}>|</span>
              <a
                href="https://github.com/LaxExe/repolens"
                target="_blank"
                rel="noopener noreferrer"
                className="hover:underline"
                style={{ color: "var(--text)" }}
              >
                LaxExe/repolens
              </a>
            </div>

            <h1 className="mt-5 text-[34px] font-semibold leading-[1.12] tracking-[-0.03em] sm:text-[46px]">
              Ask any public GitHub repository a question. Every claim cites the exact lines.
            </h1>

            <p
              className="mt-4 max-w-2xl text-[16px] leading-[1.65] sm:text-[17px]"
              style={{ color: "var(--text-secondary)" }}
            >
              RepoLens indexes source code at a fixed commit, searches by both meaning and exact
              identifiers, and checks every <code>[path:start-end]</code> citation against the code
              the model actually read. Try a small repository right here in the browser, or download
              the full CLI and Docker stack for larger codebases.
            </p>

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <a
                href="#download"
                className="inline-flex h-10 items-center gap-2 rounded-lg border px-4 text-[13.5px] font-medium transition-colors hover:bg-[var(--surface)]"
                style={{ borderColor: "var(--border)", color: "var(--text)" }}
              >
                <Download className="h-4 w-4" />
                Download full tool
              </a>
              <a
                href="#how-it-works"
                className="inline-flex h-10 items-center gap-1.5 rounded-lg px-3 text-[13.5px] font-medium transition-colors hover:bg-[var(--surface)]"
                style={{ color: "var(--text-secondary)" }}
              >
                How it works
                <ArrowDown className="h-3.5 w-3.5" />
              </a>
              <a
                href="https://github.com/LaxExe/repolens/blob/main/docs/HOW_IT_WORKS.md"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-10 items-center gap-1.5 rounded-lg px-3 text-[13.5px] font-medium transition-colors hover:bg-[var(--surface)]"
                style={{ color: "var(--text-secondary)" }}
              >
                <BookOpen className="h-3.5 w-3.5" />
                Deep-dive docs
              </a>
            </div>
          </div>

          {/* Interactive Browser Tool */}
          <div className="mt-10">
            <RepoPlayground />
          </div>

          {/* Quiet stack line */}
          <div
            className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono text-[11.5px]"
            style={{ color: "var(--text-muted)" }}
          >
            {STACK_ITEMS.map((item, idx) => (
              <span key={item} className="inline-flex items-center gap-4">
                <span>{item}</span>
                {idx < STACK_ITEMS.length - 1 && (
                  <span style={{ color: "var(--border-strong)" }}>·</span>
                )}
              </span>
            ))}
          </div>
        </section>

        <HowItWorks />
        <ModesAndArchitecture />
        <DownloadSection />
      </main>

      <footer
        className="border-t py-10 text-[13px]"
        style={{ borderColor: "var(--border)", color: "var(--text-muted)" }}
      >
        <div className="mx-auto flex max-w-[1080px] flex-col justify-between gap-4 px-5 sm:flex-row sm:items-center sm:px-6">
          <div>
            <span className="font-semibold" style={{ color: "var(--text)" }}>
              RepoLens
            </span>{" "}
            — Answers are generated from indexed code and can still be wrong; always check the
            cited lines.
          </div>
          <div className="flex flex-wrap items-center gap-5">
            <a
              href="https://github.com/LaxExe/repolens"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 transition-colors hover:text-[var(--text)]"
            >
              <Github className="h-3.5 w-3.5" />
              GitHub
            </a>
            <a
              href="https://github.com/LaxExe/repolens/blob/main/docs/HOW_IT_WORKS.md"
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-[var(--text)]"
            >
              HOW_IT_WORKS.md
            </a>
            <a
              href="https://github.com/LaxExe/repolens/archive/refs/heads/main.zip"
              className="transition-colors hover:text-[var(--text)]"
            >
              Download (.zip)
            </a>
            <span>MIT License</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
