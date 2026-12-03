import type { CodeChunk, RetrievedChunk } from "./types";

// Direct TypeScript port of src/repolens/retrieval/tokenize.py and fusion.py.
const IDENT_RE = /[A-Za-z_][A-Za-z0-9_-]*|\d+/g;
const PART_RE = /[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+/g;

const RAW_STOPWORDS = new Set(
  (
    "a about above after again against all am an and any are as at be because been before " +
    "being below between both but by can could did do does doing done down during each few " +
    "for from further had has have having he her here hers him his how i if in into is it " +
    "its itself just me more most my no nor not now of off on once only or other our ours " +
    "out over own same she should so some such than that the their theirs them then there " +
    "these they this those through to too under until up very was we were what when where " +
    "which while who whom why will with would you your yours yourself explain show tell find " +
    "give list describe happen happens happening work works working used use uses using get " +
    "gets code codebase function functions method methods class classes file files repo " +
    "repository implemented implementation implement defined define defines handle handled " +
    "handles project app application thing things way ways part parts"
  ).split(" ")
);

const KEEP_WORDS = new Set(["get", "set", "id", "use"]);

export function splitIdentifier(identifier: string): string[] {
  const parts: string[] = [];
  for (const piece of identifier.split(/[_-]+/)) {
    if (!piece) continue;
    const matches = piece.match(PART_RE);
    if (matches) {
      for (const m of matches) {
        parts.push(m.toLowerCase());
      }
    }
  }
  return parts;
}

export function expandIdentifier(identifier: string): string[] {
  const parts = splitIdentifier(identifier);
  const joined = parts.join("");
  if (!joined) return [];
  return parts.length > 1 ? [joined, ...parts] : [joined];
}

export function extractWords(text: string): string[] {
  const out: string[] = [];
  const matches = text.match(IDENT_RE);
  if (!matches) return out;
  for (const token of matches) {
    for (const expanded of expandIdentifier(token)) {
      out.push(expanded);
    }
  }
  return out;
}

export function questionTerms(question: string): string[] {
  const seen = new Set<string>();
  const terms: string[] = [];
  for (const w of extractWords(question)) {
    if (w.length < 2) continue;
    if (RAW_STOPWORDS.has(w) && !KEEP_WORDS.has(w)) continue;
    if (!/^[a-z0-9]+$/.test(w)) continue;
    if (!seen.has(w)) {
      seen.add(w);
      terms.push(w);
    }
  }
  return terms;
}

export interface FusedRank {
  chunkId: number;
  score: number;
  ranks: Record<string, number>;
}

export function reciprocalRankFusion(
  rankedLists: Record<string, number[]>,
  k = 60
): FusedRank[] {
  const fused = new Map<number, FusedRank>();
  for (const [name, ids] of Object.entries(rankedLists)) {
    ids.forEach((chunkId, idx) => {
      const rank = idx + 1;
      let entry = fused.get(chunkId);
      if (!entry) {
        entry = { chunkId, score: 0, ranks: {} };
        fused.set(chunkId, entry);
      }
      entry.score += 1 / (k + rank);
      entry.ranks[name] = rank;
    });
  }
  return [...fused.values()].sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    const bestA = Math.min(...Object.values(a.ranks));
    const bestB = Math.min(...Object.values(b.ranks));
    if (bestA !== bestB) return bestA - bestB;
    return a.chunkId - b.chunkId;
  });
}

export function keywordSearchChunks(
  chunks: CodeChunk[],
  question: string,
  limit = 40
): Array<{ chunkId: number; score: number }> {
  const terms = questionTerms(question);
  if (terms.length === 0 || chunks.length === 0) return [];

  const termSet = new Set(terms);
  const docFreq = new Map<string, number>();

  // Pre-tokenize high-weight metadata (path, symbol, signature) and body text per chunk.
  const docs = chunks.map((chunk) => {
    const highSource = [
      chunk.path.replace(/[/.]/g, " "),
      chunk.symbolName ?? "",
      chunk.parentSymbol ?? "",
      chunk.signature ?? "",
    ].join(" ");
    const highTokens = extractWords(highSource);
    const bodyTokens = extractWords(chunk.content.slice(0, 20_000));

    const tf = new Map<string, number>();
    for (const t of highTokens) {
      if (termSet.has(t)) tf.set(t, (tf.get(t) ?? 0) + 3.0);
    }
    for (const t of bodyTokens) {
      if (termSet.has(t)) tf.set(t, (tf.get(t) ?? 0) + 1.0);
    }
    for (const t of tf.keys()) {
      docFreq.set(t, (docFreq.get(t) ?? 0) + 1);
    }
    return {
      chunkId: chunk.id,
      length: Math.max(highTokens.length + bodyTokens.length, 1),
      tf,
    };
  });

  const avgLen =
    docs.reduce((acc, d) => acc + d.length, 0) / Math.max(docs.length, 1);
  const N = docs.length;
  const k1 = 1.5;
  const b = 0.75;

  const scored: Array<{ chunkId: number; score: number }> = [];
  for (const doc of docs) {
    if (doc.tf.size === 0) continue;
    let score = 0;
    for (const [term, freq] of doc.tf.entries()) {
      const df = docFreq.get(term) ?? 1;
      const idf = Math.log(1 + (N - df + 0.5) / (df + 0.5));
      const denom = freq + k1 * (1 - b + (b * doc.length) / avgLen);
      score += idf * ((freq * (k1 + 1)) / denom);
    }
    // Mild coverage bonus for matching multiple distinct query terms.
    const coverage = doc.tf.size / terms.length;
    score *= 1 + coverage * 0.35;
    scored.push({ chunkId: doc.chunkId, score });
  }

  scored.sort((a, b) => b.score - a.score || a.chunkId - b.chunkId);
  return scored.slice(0, limit);
}

function dotProduct(a: number[], b: number[]): number {
  let sum = 0;
  const len = Math.min(a.length, b.length);
  for (let i = 0; i < len; i++) sum += a[i] * b[i];
  return sum;
}

function l2Normalize(vec: number[]): number[] {
  const norm = Math.sqrt(vec.reduce((s, v) => s + v * v, 0)) || 1;
  return vec.map((v) => v / norm);
}

async function embedWithGemini(
  texts: string[],
  apiKey: string,
  isQuery: boolean
): Promise<number[][] | null> {
  if (texts.length === 0) return [];
  const model = "gemini-embedding-001";
  const taskType = isQuery ? "CODE_RETRIEVAL_QUERY" : "RETRIEVAL_DOCUMENT";

  try {
    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${model}:batchEmbedContents?key=${encodeURIComponent(apiKey)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.timeout(12_000),
        body: JSON.stringify({
          requests: texts.map((text) => ({
            model: `models/${model}`,
            taskType,
            outputDimensionality: 256,
            content: { parts: [{ text: text.slice(0, 3500) }] },
          })),
        }),
      }
    );
    if (!res.ok) return null;
    const data = (await res.json()) as { embeddings?: Array<{ values?: number[] }> };
    if (!data.embeddings || data.embeddings.length !== texts.length) return null;
    return data.embeddings.map((e) => l2Normalize(e.values ?? []));
  } catch {
    return null;
  }
}

export async function retrieveChunks(params: {
  owner: string;
  name: string;
  commitSha: string;
  chunks: CodeChunk[];
  question: string;
  topK?: number;
  geminiApiKey?: string | null;
}): Promise<{ results: RetrievedChunk[]; usedVectors: boolean }> {
  const { owner, name, commitSha, chunks, question, topK = 8, geminiApiKey } = params;
  const chunkById = new Map<number, CodeChunk>(chunks.map((c) => [c.id, c]));

  const kwRanked = keywordSearchChunks(chunks, question, 40);
  const kwIds = kwRanked.map((r) => r.chunkId);
  const kwScoreMap = new Map(kwRanked.map((r) => [r.chunkId, r.score]));

  // If no keyword hits at all (e.g. very broad overview question), seed with README + top files.
  const fallbackIds =
    kwIds.length > 0
      ? kwIds
      : chunks
          .slice(0, Math.min(20, chunks.length))
          .map((c) => c.id);

  let vectorIds: number[] = [];
  let usedVectors = false;

  // Optional semantic re-ranking / hybrid fusion with Gemini embeddings when API key is provided
  // and candidate pool is small enough for sub-second serverless execution.
  if (geminiApiKey && chunks.length > 0) {
    // Score top keyword candidates plus representative chunks from other files (up to 45 chunks).
    const poolIds: number[] = [];
    const seen = new Set<number>();
    for (const id of fallbackIds.slice(0, 28)) {
      if (!seen.has(id)) {
        seen.add(id);
        poolIds.push(id);
      }
    }
    for (const c of chunks) {
      if (poolIds.length >= 45) break;
      if (!seen.has(c.id)) {
        seen.add(c.id);
        poolIds.push(c.id);
      }
    }

    const poolChunks = poolIds
      .map((id) => chunkById.get(id))
      .filter((c): c is CodeChunk => Boolean(c));

    const [queryVecs, docVecs] = await Promise.all([
      embedWithGemini([question], geminiApiKey, true),
      embedWithGemini(
        poolChunks.map((c) => `${c.header}\n${c.content}`),
        geminiApiKey,
        false
      ),
    ]);

    if (queryVecs && queryVecs[0] && docVecs && docVecs.length === poolChunks.length) {
      usedVectors = true;
      const qv = queryVecs[0];
      const vecScored = poolChunks.map((c, i) => ({
        chunkId: c.id,
        sim: dotProduct(qv, docVecs[i]),
      }));
      vecScored.sort((a, b) => b.sim - a.sim);
      vectorIds = vecScored.map((v) => v.chunkId);
    }
  }

  const rankedLists: Record<string, number[]> = { keyword: fallbackIds };
  if (usedVectors && vectorIds.length > 0) {
    rankedLists.vector = vectorIds;
  }

  const fused = reciprocalRankFusion(rankedLists, 60).slice(0, topK);

  const results: RetrievedChunk[] = fused
    .map((f): RetrievedChunk | null => {
      const chunk = chunkById.get(f.chunkId);
      if (!chunk) return null;
      const anchor =
        chunk.startLine === chunk.endLine
          ? `#L${chunk.startLine}`
          : `#L${chunk.startLine}-L${chunk.endLine}`;
      return {
        id: chunk.id,
        path: chunk.path,
        language: chunk.language,
        startLine: chunk.startLine,
        endLine: chunk.endLine,
        symbolName: chunk.parentSymbol && chunk.symbolName
          ? `${chunk.parentSymbol}.${chunk.symbolName}`
          : chunk.symbolName,
        signature: chunk.signature,
        content: chunk.content,
        score: Number((usedVectors ? f.score : kwScoreMap.get(chunk.id) ?? f.score).toFixed(4)),
        keywordRank: f.ranks.keyword ?? null,
        vectorRank: f.ranks.vector ?? null,
        githubUrl: `https://github.com/${owner}/${name}/blob/${commitSha}/${chunk.path}${anchor}`,
      };
    })
    .filter((r): r is RetrievedChunk => r !== null);

  return { results, usedVectors };
}
