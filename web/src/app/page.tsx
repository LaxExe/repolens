import Link from "next/link";
import { DownloadSection } from "@/components/DownloadSection";
import { HowItWorks } from "@/components/HowItWorks";
import { Navbar } from "@/components/Navbar";
import { RepoPlayground } from "@/components/RepoPlayground";

export default function HomePage() {
  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="mx-auto max-w-[820px] px-5">
        <section className="pb-14 pt-12 sm:pt-16">
          <h1 className="text-[28px] font-semibold leading-[1.2] tracking-[-0.025em] sm:text-[34px]">
            Ask any public GitHub repo a question.
          </h1>
          <p
            className="mt-2.5 max-w-[600px] text-[15px] leading-[1.6]"
            style={{ color: "var(--text-secondary)" }}
          >
            RepoLens indexes code at a fixed commit and answers with verified links to the exact
            lines. Try a small repository below, or{" "}
            <a
              href="#download"
              className="text-[var(--text)] underline decoration-[var(--border-strong)] underline-offset-4 transition-colors hover:text-[var(--accent)] hover:decoration-[var(--accent)]"
            >
              download the full tool
            </a>{" "}
            for larger codebases.
          </p>

          <div className="mt-7">
            <RepoPlayground />
          </div>
        </section>

        <HowItWorks />
        <DownloadSection />
      </main>

      <footer
        className="border-t py-8 text-[12.5px]"
        style={{ borderColor: "var(--border)", color: "var(--text-muted)" }}
      >
        <div className="mx-auto flex max-w-[820px] flex-wrap items-center justify-between gap-3 px-5">
          <span>RepoLens · MIT License</span>
          <div className="flex items-center gap-4">
            <a
              href="https://github.com/LaxExe/repolens"
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-[var(--accent)]"
            >
              GitHub
            </a>
            <Link href="/guide" className="transition-colors hover:text-[var(--accent)]">
              Technical guide
            </Link>
            <a
              href="https://github.com/LaxExe/repolens/archive/refs/heads/main.zip"
              className="transition-colors hover:text-[var(--accent)]"
            >
              Download .zip
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
