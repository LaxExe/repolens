import type { RetrievedChunk, ValidatedCitation } from "./types";

// Port of src/repolens/generation/citations.py
const BRACKET_RE = /\[([^\[\]\n]{3,400})\](?!\()/g;
const ITEM_RE = /^\s*`?([^\s`:\[\]]+?)`?\s*:\s*L?(\d+)(?:\s*[-–]\s*L?(\d+))?\s*$/;

export interface ParsedCitation {
  path: string;
  startLine: number;
  endLine: number;
}

export function parseGroup(inner: string): ParsedCitation[] | null {
  const items = inner
    .split(/[;,]\s*(?=`?[^\s`:]+:)/)
    .filter((s) => s.trim().length > 0);
  const parsed: ParsedCitation[] = [];
  for (const item of items) {
    const m = ITEM_RE.exec(item);
    if (!m) return null;
    const path = m[1].replace(/^\.\//, "");
    const startLine = Number.parseInt(m[2], 10);
    const endLine = Number.parseInt(m[3] ?? m[2], 10);
    parsed.push({ path, startLine, endLine });
  }
  return parsed.length > 0 ? parsed : null;
}

export function parseCitations(text: string): ParsedCitation[] {
  const seen = new Set<string>();
  const out: ParsedCitation[] = [];
  for (const match of text.matchAll(BRACKET_RE)) {
    const group = parseGroup(match[1]);
    if (!group) continue;
    for (const c of group) {
      const key = `${c.path}:${c.startLine}-${c.endLine}`;
      if (!seen.has(key)) {
        seen.add(key);
        out.push(c);
      }
    }
  }
  return out;
}

export function githubBlobUrl(
  owner: string,
  name: string,
  sha: string,
  path: string,
  start: number,
  end: number
): string {
  const anchor = start === end ? `#L${start}` : `#L${start}-L${end}`;
  return `https://github.com/${owner}/${name}/blob/${sha}/${path}${anchor}`;
}

export function validateCitations(params: {
  text: string;
  evidence: Pick<RetrievedChunk, "path" | "startLine" | "endLine">[];
  fileLineCounts: Record<string, number>;
  owner: string;
  name: string;
  sha: string;
}): ValidatedCitation[] {
  const { text, evidence, fileLineCounts, owner, name, sha } = params;
  const parsed = parseCitations(text);

  return parsed.map((p) => {
    const lineCount = fileLineCounts[p.path];
    if (lineCount === undefined) {
      return { ...p, valid: false, reason: "unknown_file" };
    }
    if (p.startLine < 1 || p.endLine < p.startLine || p.startLine > lineCount) {
      return { ...p, valid: false, reason: "bad_range" };
    }
    const overlaps = evidence.some(
      (e) => e.path === p.path && e.startLine <= p.endLine && p.startLine <= e.endLine
    );
    if (!overlaps) {
      return { ...p, valid: false, reason: "not_in_evidence" };
    }
    return {
      ...p,
      valid: true,
      url: githubBlobUrl(owner, name, sha, p.path, p.startLine, Math.min(p.endLine, lineCount)),
    };
  });
}
