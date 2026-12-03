export interface CodeChunk {
  id: number;
  path: string;
  language: string | null;
  startLine: number;
  endLine: number;
  symbolName: string | null;
  parentSymbol: string | null;
  signature: string | null;
  header: string;
  content: string;
}

export interface IndexedRepo {
  owner: string;
  name: string;
  slug: string;
  description: string | null;
  defaultBranch: string;
  commitSha: string;
  shortSha: string;
  githubUrl: string;
  fileCount: number;
  chunkCount: number;
  totalLines: number;
  truncated: boolean;
  skippedFiles: number;
  repoMap: string;
  fileLineCounts: Record<string, number>;
  chunks: CodeChunk[];
  indexedAt: string;
}

export interface RetrievedChunk {
  id: number;
  path: string;
  language: string | null;
  startLine: number;
  endLine: number;
  symbolName: string | null;
  signature: string | null;
  content: string;
  score: number;
  keywordRank: number | null;
  vectorRank: number | null;
  githubUrl: string;
}

export interface ValidatedCitation {
  path: string;
  startLine: number;
  endLine: number;
  valid: boolean;
  reason?: string;
  url?: string;
}
