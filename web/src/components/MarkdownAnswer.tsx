"use client";

import React from "react";
import { Check, AlertTriangle } from "lucide-react";
import { parseGroup } from "@/lib/citations";
import type { ValidatedCitation } from "@/lib/types";

interface MarkdownAnswerProps {
  text: string;
  citations: ValidatedCitation[];
  onSelectCitation?: (citation: ValidatedCitation) => void;
}

const TOKEN_RE = /(\[[^\[\]\n]{3,400}\](?!\()|`[^`\n]+`|\*\*[^*\n]+\*\*)/g;

export function MarkdownAnswer({
  text,
  citations,
  onSelectCitation,
}: MarkdownAnswerProps) {
  const citationMap = new Map<string, ValidatedCitation>();
  for (const c of citations) {
    citationMap.set(`${c.path}:${c.startLine}-${c.endLine}`, c);
  }

  function renderInline(line: string, keyPrefix: string): React.ReactNode[] {
    const nodes: React.ReactNode[] = [];
    let lastIndex = 0;

    for (const match of line.matchAll(TOKEN_RE)) {
      const idx = match.index ?? 0;
      if (idx > lastIndex) {
        nodes.push(line.slice(lastIndex, idx));
      }
      const token = match[0];

      if (token.startsWith("[") && token.endsWith("]")) {
        const inner = token.slice(1, -1);
        const group = parseGroup(inner);
        if (group) {
          group.forEach((p, gi) => {
            const k = `${p.path}:${p.startLine}-${p.endLine}`;
            const label =
              p.startLine === p.endLine
                ? `${p.path}:${p.startLine}`
                : `${p.path}:${p.startLine}-${p.endLine}`;
            const validated = citationMap.get(k);

            if (validated?.valid && validated.url) {
              nodes.push(
                <button
                  key={`${keyPrefix}-c-${idx}-${gi}`}
                  type="button"
                  onClick={() => onSelectCitation?.(validated)}
                  title="Verified against retrieved code — click to inspect lines"
                  className="mx-0.5 inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11.5px] leading-tight transition-colors hover:underline"
                  style={{
                    backgroundColor: "var(--accent-soft)",
                    borderColor: "var(--accent-border)",
                    color: "var(--accent)",
                  }}
                >
                  <Check className="h-2.5 w-2.5 shrink-0" style={{ color: "var(--verified)" }} />
                  <span>{label}</span>
                </button>
              );
            } else if (citations.length > 0) {
              const reason = validated?.reason ?? "unverified";
              nodes.push(
                <span
                  key={`${keyPrefix}-u-${idx}-${gi}`}
                  title={`Unverified citation (${reason})`}
                  className="mx-0.5 inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11.5px] leading-tight line-through decoration-dotted"
                  style={{
                    backgroundColor: "var(--warn-soft)",
                    borderColor: "var(--warn-border)",
                    color: "var(--warn)",
                  }}
                >
                  <AlertTriangle className="h-2.5 w-2.5 shrink-0" />
                  <span>{label}</span>
                </span>
              );
            } else {
              // While still streaming before final verification pass completes.
              nodes.push(
                <span
                  key={`${keyPrefix}-s-${idx}-${gi}`}
                  className="mx-0.5 inline-block rounded border px-1.5 py-0.5 font-mono text-[11.5px] leading-tight"
                  style={{
                    backgroundColor: "var(--code-bg)",
                    borderColor: "var(--border)",
                    color: "var(--text-secondary)",
                  }}
                >
                  {label}
                </span>
              );
            }
          });
        } else {
          nodes.push(token);
        }
      } else if (token.startsWith("`") && token.endsWith("`")) {
        nodes.push(
          <code
            key={`${keyPrefix}-code-${idx}`}
            className="rounded px-1.5 py-0.5 font-mono text-[0.86em]"
            style={{ backgroundColor: "var(--code-bg)", color: "var(--text)" }}
          >
            {token.slice(1, -1)}
          </code>
        );
      } else if (token.startsWith("**") && token.endsWith("**")) {
        nodes.push(
          <strong key={`${keyPrefix}-b-${idx}`} className="font-semibold">
            {token.slice(2, -2)}
          </strong>
        );
      } else {
        nodes.push(token);
      }

      lastIndex = idx + token.length;
    }

    if (lastIndex < line.length) {
      nodes.push(line.slice(lastIndex));
    }
    return nodes;
  }

  // Split text into code blocks and regular markdown blocks cleanly.
  const segments = text.split(/(```[\s\S]*?```)/g);

  return (
    <div className="space-y-3 text-[14.5px] leading-[1.68]" style={{ color: "var(--text)" }}>
      {segments.map((segment, segIdx) => {
        if (segment.startsWith("```") && segment.endsWith("```")) {
          const inner = segment.slice(3, -3);
          const firstNewline = inner.indexOf("\n");
          const code = firstNewline >= 0 ? inner.slice(firstNewline + 1) : inner;
          return (
            <pre
              key={`pre-${segIdx}`}
              className="overflow-x-auto rounded-lg border p-3.5 font-mono text-[12.5px] leading-[1.55]"
              style={{
                backgroundColor: "var(--code-bg)",
                borderColor: "var(--border)",
                color: "var(--text)",
              }}
            >
              <code>{code.trimEnd()}</code>
            </pre>
          );
        }

        const blocks = segment.split(/\n{2,}/).filter((b) => b.trim().length > 0);
        return blocks.map((block, bIdx) => {
          const lines = block.split("\n").filter((l) => l.trim().length > 0);
          const isList = lines.every((l) => /^\s*([-*]|\d+\.)\s+/.test(l));
          if (isList) {
            return (
              <ul
                key={`ul-${segIdx}-${bIdx}`}
                className="list-disc space-y-1.5 pl-5"
              >
                {lines.map((item, lIdx) => {
                  const cleaned = item.replace(/^\s*([-*]|\d+\.)\s+/, "");
                  return (
                    <li key={`li-${segIdx}-${bIdx}-${lIdx}`}>
                      {renderInline(cleaned, `li-${segIdx}-${bIdx}-${lIdx}`)}
                    </li>
                  );
                })}
              </ul>
            );
          }

          if (lines.length === 1 && /^#{1,3}\s+/.test(lines[0])) {
            const heading = lines[0].replace(/^#{1,3}\s+/, "");
            return (
              <h4
                key={`h-${segIdx}-${bIdx}`}
                className="pt-1 text-[14px] font-semibold tracking-tight"
              >
                {renderInline(heading, `h-${segIdx}-${bIdx}`)}
              </h4>
            );
          }

          return (
            <p key={`p-${segIdx}-${bIdx}`}>
              {lines.map((line, lIdx) => (
                <React.Fragment key={`pl-${segIdx}-${bIdx}-${lIdx}`}>
                  {lIdx > 0 && <br />}
                  {renderInline(line, `p-${segIdx}-${bIdx}-${lIdx}`)}
                </React.Fragment>
              ))}
            </p>
          );
        });
      })}
    </div>
  );
}
