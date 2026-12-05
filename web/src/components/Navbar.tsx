"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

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
      // Ignore storage errors.
    }
  }

  return (
    <header className="border-b" style={{ borderColor: "var(--border)" }}>
      <div className="mx-auto flex h-14 max-w-[820px] items-center justify-between px-5">
        <Link
          href="/"
          className="text-[15px] font-semibold tracking-tight text-[var(--text)] transition-colors hover:text-[var(--accent)]"
        >
          RepoLens
        </Link>

        <nav
          aria-label="Primary"
          className="flex items-center gap-5 text-[13.5px] text-[var(--text-secondary)]"
        >
          <Link href="/#how-it-works" className="transition-colors hover:text-[var(--accent)]">
            How it works
          </Link>
          <Link href="/guide" className="transition-colors hover:text-[var(--accent)]">
            Guide
          </Link>
          <Link href="/#download" className="transition-colors hover:text-[var(--accent)]">
            Download
          </Link>
          <a
            href="https://github.com/LaxExe/repolens"
            target="_blank"
            rel="noopener noreferrer"
            className="transition-colors hover:text-[var(--accent)]"
          >
            GitHub
          </a>
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            className="inline-flex h-7 w-7 items-center justify-center rounded text-[var(--text-secondary)] transition-colors hover:bg-[var(--surface)] hover:text-[var(--text)]"
          >
            {mounted && theme === "dark" ? (
              <Sun className="h-3.5 w-3.5" />
            ) : (
              <Moon className="h-3.5 w-3.5" />
            )}
          </button>
        </nav>
      </div>
    </header>
  );
}
