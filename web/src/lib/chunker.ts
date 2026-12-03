import type { FetchedFile } from "./github";
import type { CodeChunk } from "./types";

const MAX_CHUNK_LINES = 95;
const FIXED_WINDOW_LINES = 60;
const FIXED_OVERLAP_LINES = 10;

interface Boundary {
  lineIndex: number; // 0-based
  symbolName: string;
  parentSymbol: string | null;
  signature: string;
}

const PY_CLASS_RE = /^(\s*)class\s+([A-Za-z_][A-Za-z0-9_]*)\b/;
const PY_DEF_RE = /^(\s*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(/;
const JS_FN_RE =
  /^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(/;
const JS_CLASS_RE = /^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)\b/;
const JS_ARROW_RE =
  /^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*=>/;
const GO_FUNC_RE = /^func\s+(?:\([^)]+\)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(/;
const GO_TYPE_RE = /^type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b/;
const RUST_ITEM_RE =
  /^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl)\s+([A-Za-z_][A-Za-z0-9_]*)/;
const JAVA_TYPE_RE =
  /^\s*(?:public|protected|private)?\s*(?:static\s+|final\s+|abstract\s+)*(?:class|interface|record|enum)\s+([A-Za-z_][A-Za-z0-9_]*)/;
const MD_HEADING_RE = /^(#{1,3})\s+(.+?)\s*$/;

function detectBoundaries(lines: string[], language: string | null): Boundary[] {
  const out: Boundary[] = [];
  let currentClass: { name: string; indent: number } | null = null;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) continue;

    if (language === "python") {
      const indent = line.length - line.trimStart().length;
      if (currentClass && indent <= currentClass.indent && !trimmed.startsWith("#") && !trimmed.startsWith("@")) {
        currentClass = null;
      }
      const cm = PY_CLASS_RE.exec(line);
      if (cm) {
        currentClass = { name: cm[2], indent: cm[1].length };
        out.push({
          lineIndex: i,
          symbolName: cm[2],
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
        continue;
      }
      const dm = PY_DEF_RE.exec(line);
      if (dm) {
        const parent = currentClass && dm[1].length > currentClass.indent ? currentClass.name : null;
        out.push({
          lineIndex: i,
          symbolName: dm[2],
          parentSymbol: parent,
          signature: trimmed.slice(0, 140),
        });
      }
      continue;
    }

    if (language === "javascript" || language === "typescript") {
      const m = JS_FN_RE.exec(line) || JS_CLASS_RE.exec(line) || JS_ARROW_RE.exec(line);
      if (m) {
        out.push({
          lineIndex: i,
          symbolName: m[1],
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
      }
      continue;
    }

    if (language === "go") {
      const m = GO_FUNC_RE.exec(line) || GO_TYPE_RE.exec(line);
      if (m) {
        out.push({
          lineIndex: i,
          symbolName: m[1],
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
      }
      continue;
    }

    if (language === "rust") {
      const m = RUST_ITEM_RE.exec(line);
      if (m) {
        out.push({
          lineIndex: i,
          symbolName: m[1],
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
      }
      continue;
    }

    if (language === "java") {
      const m = JAVA_TYPE_RE.exec(line);
      if (m) {
        out.push({
          lineIndex: i,
          symbolName: m[1],
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
      }
      continue;
    }

    if (language === "markdown") {
      const m = MD_HEADING_RE.exec(line);
      if (m) {
        out.push({
          lineIndex: i,
          symbolName: m[2].slice(0, 80),
          parentSymbol: null,
          signature: trimmed.slice(0, 140),
        });
      }
    }
  }

  return out;
}

function makeHeader(
  slug: string,
  path: string,
  symbolName: string | null,
  parentSymbol: string | null,
  signature: string | null
): string {
  const qualified = parentSymbol && symbolName ? `${parentSymbol}.${symbolName}` : symbolName;
  const parts = [`repo: ${slug}`, `file: ${path}`];
  if (qualified) parts.push(`symbol: ${qualified}`);
  if (signature) parts.push(`signature: ${signature}`);
  return `# ${parts.join(" | ")}`;
}

function splitRange(
  slug: string,
  file: FetchedFile,
  lines: string[],
  startIdx: number,
  endIdxExclusive: number,
  symbolName: string | null,
  parentSymbol: string | null,
  signature: string | null,
  nextId: () => number
): CodeChunk[] {
  const chunks: CodeChunk[] = [];
  const span = endIdxExclusive - startIdx;
  if (span <= 0) return chunks;

  if (span <= MAX_CHUNK_LINES) {
    const content = lines.slice(startIdx, endIdxExclusive).join("\n");
    if (!content.trim()) return chunks;
    chunks.push({
      id: nextId(),
      path: file.path,
      language: file.language,
      startLine: startIdx + 1,
      endLine: endIdxExclusive,
      symbolName,
      parentSymbol,
      signature,
      header: makeHeader(slug, file.path, symbolName, parentSymbol, signature),
      content,
    });
    return chunks;
  }

  const step = FIXED_WINDOW_LINES - FIXED_OVERLAP_LINES;
  for (let i = startIdx; i < endIdxExclusive; i += step) {
    const stop = Math.min(i + FIXED_WINDOW_LINES, endIdxExclusive);
    const content = lines.slice(i, stop).join("\n");
    if (content.trim()) {
      chunks.push({
        id: nextId(),
        path: file.path,
        language: file.language,
        startLine: i + 1,
        endLine: stop,
        symbolName,
        parentSymbol,
        signature,
        header: makeHeader(slug, file.path, symbolName, parentSymbol, signature),
        content,
      });
    }
    if (stop >= endIdxExclusive) break;
  }
  return chunks;
}

export function chunkRepositoryFiles(slug: string, files: FetchedFile[]): CodeChunk[] {
  let idCounter = 1;
  const nextId = () => idCounter++;
  const allChunks: CodeChunk[] = [];

  for (const file of files) {
    const lines = file.content.split("\n");
    if (lines.length > 0 && lines[lines.length - 1] === "") {
      lines.pop();
    }
    if (lines.length === 0) continue;

    const boundaries = detectBoundaries(lines, file.language);
    if (boundaries.length === 0) {
      allChunks.push(
        ...splitRange(slug, file, lines, 0, lines.length, null, null, null, nextId)
      );
      continue;
    }

    // Keep module header / imports if substantial before the first symbol.
    if (boundaries[0].lineIndex >= 3) {
      allChunks.push(
        ...splitRange(
          slug,
          file,
          lines,
          0,
          boundaries[0].lineIndex,
          "module_header",
          null,
          null,
          nextId
        )
      );
    }

    for (let i = 0; i < boundaries.length; i++) {
      const curr = boundaries[i];
      const nextStart = i + 1 < boundaries.length ? boundaries[i + 1].lineIndex : lines.length;
      allChunks.push(
        ...splitRange(
          slug,
          file,
          lines,
          curr.lineIndex,
          nextStart,
          curr.symbolName,
          curr.parentSymbol,
          curr.signature,
          nextId
        )
      );
    }
  }

  return allChunks;
}

export function buildRepoMap(
  slug: string,
  files: FetchedFile[],
  chunks: CodeChunk[]
): string {
  const symbolsByFile = new Map<string, string[]>();
  for (const chunk of chunks) {
    if (!chunk.symbolName || chunk.symbolName === "module_header") continue;
    const label = chunk.parentSymbol
      ? `${chunk.parentSymbol}.${chunk.symbolName}`
      : chunk.symbolName;
    const list = symbolsByFile.get(chunk.path) ?? [];
    if (!list.includes(label) && list.length < 8) {
      list.push(label);
      symbolsByFile.set(chunk.path, list);
    }
  }

  const lines: string[] = [`# ${slug} (${files.length} indexed files)`];
  for (const file of files.slice(0, 90)) {
    const syms = symbolsByFile.get(file.path);
    const suffix = syms && syms.length > 0 ? ` — ${syms.join(", ")}` : "";
    lines.push(`- ${file.path} (${file.lineCount}L)${suffix}`);
  }
  if (files.length > 90) {
    lines.push(`... and ${files.length - 90} more files`);
  }

  const readme = files.find((f) => /^readme(\.[a-z]+)?$/i.test(f.path));
  if (readme) {
    const excerpt = readme.content
      .split("\n")
      .slice(0, 18)
      .join("\n")
      .trim()
      .slice(0, 700);
    if (excerpt) {
      lines.push("", "README excerpt:", excerpt);
    }
  }

  return lines.join("\n");
}
