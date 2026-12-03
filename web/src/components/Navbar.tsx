"use client";

import { useEffect, useState } from "react";
import { Github, Moon, Sun, Download } from "lucide-react";

export function Navbar() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark") {
      setTheme(attr);
    } else {
      setTheme(
        window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"
      );
    }
  }, []);

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem("repolens-theme", next);
    } catch {
      // Ignore storage errors in private windows.
    }
  }

  return (
    <header
      className="sticky top-0 z-30 border-b backdrop-blur-md"
      style={{
        borderColor: "var(--border)",
        backgroundColor: "color-mix(in srgb, var(--bg) 88%, transparent)",
      }}
    >
      <div className="mx-auto flex h-14 max-w-[1080px] items-center justify-between px-5 sm:px-6">
        <a
          href="#"
          className="flex items-center gap-2.5 text-[15px] font-semibold tracking-tight"
          style={{ color: "var(--text)" }}
        >
          <svg
            width="20"
            height="20"
            viewBox="0 0 20 20"
            fill="none"
            aria-hidden="true"
            className="shrink-0"
          >
            <rect
              x="1.5"
              y="1.5"
              width="17"
              height="17"
              rx="4"
              stroke="currentColor"
              strokeWidth="1.5"
            />
            <circle cx="9.2" cy="9.2" r="3.4" stroke="var(--accent)" strokeWidth="1.6" />
            <path
              d="M11.8 11.8L14.8 14.8"
              stroke="var(--accent)"
              strokeWidth="1.6"
              strokeLinecap="round"
            />
          </svg>
          <span>
            Repo<span style={{ color: "var(--accent)" }}>Lens</span>
          </span>
        </a>

        <nav
          aria-label="Primary"
          className="hidden items-center gap-6 text-[13.5px] md:flex"
          style={{ color: "var(--text-secondary)" }}
        >
          <a href="#try" className="transition-colors hover:text-[var(--text)]">
            Try in browser
          </a>
          <a href="#how-it-works" className="transition-colors hover:text-[var(--text)]">
            How it works
          </a>
          <a href="#modes" className="transition-colors hover:text-[var(--text)]">
            RAG vs. Agent
          </a>
          <a href="#evaluation" className="transition-colors hover:text-[var(--text)]">
            Evaluation
          </a>
          <a href="#download" className="transition-colors hover:text-[var(--text)]">
            Download
          </a>
        </nav>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors hover:bg-[var(--surface)]"
            style={{ borderColor: "var(--border)", color: "var(--text)" }}
          >
            {mounted && theme === "dark" ? (
              <Sun className="h-3.5 w-3.5" />
            ) : (
              <Moon className="h-3.5 w-3.5" />
            )}
          </button>

          <a
            href="#download"
            className="hidden h-8 items-center gap-1.5 rounded-md border px-3 text-[13px] font-medium transition-colors hover:bg-[var(--surface)] sm:inline-flex"
            style={{ borderColor: "var(--border)", color: "var(--text)" }}
          >
            <Download className="h-3.5 w-3.5" />
            Download
          </a>

          <a
            href="https://github.com/LaxExe/repolens"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] font-medium text-white transition-opacity hover:opacity-90"
            style={{ backgroundColor: "var(--text)", color: "var(--bg)" }}
          >
            <Github className="h-3.5 w-3.5" />
            <span>GitHub</span>
          </a>
        </div>
      </div>
    </header>
  );
}
