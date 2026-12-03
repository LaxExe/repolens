export interface RepoRef {
  owner: string;
  name: string;
  slug: string;
  httpsUrl: string;
}

export interface FetchedFile {
  path: string;
  language: string | null;
  sizeBytes: number;
  lineCount: number;
  content: string;
}

export interface FetchedRepoBundle {
  owner: string;
  name: string;
  slug: string;
  description: string | null;
  defaultBranch: string;
  commitSha: string;
  shortSha: string;
  githubUrl: string;
  files: FetchedFile[];
  truncated: boolean;
  skippedFiles: number;
}

export const BROWSER_MAX_FILES = 120;
export const BROWSER_HARD_LIMIT_FILES = 1600;
export const BROWSER_MAX_FILE_BYTES = 64 * 1024;
export const BROWSER_MAX_TOTAL_BYTES = 1_500_000;

const GITHUB_URL_RE =
  /^(?:https:\/\/(?:www\.)?github\.com\/)?([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+?)(?:\.git)?(?:\/.*)?$/;

const SKIP_DIRS = new Set([
  ".git",
  "node_modules",
  "vendor",
  "third_party",
  "dist",
  "build",
  "out",
  "target",
  ".venv",
  "venv",
  "env",
  "__pycache__",
  ".mypy_cache",
  ".pytest_cache",
  ".ruff_cache",
  ".tox",
  ".next",
  ".nuxt",
  "coverage",
  "site-packages",
  "bower_components",
  ".idea",
  ".vscode",
]);

const SKIP_EXACT_NAMES = new Set([
  "package-lock.json",
  "yarn.lock",
  "pnpm-lock.yaml",
  "poetry.lock",
  "uv.lock",
  "Cargo.lock",
  "go.sum",
  "composer.lock",
  "Gemfile.lock",
  "Pipfile.lock",
  ".env",
]);

const BINARY_EXTS = new Set([
  ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".bmp", ".svg", ".pdf", ".zip",
  ".gz", ".tar", ".tgz", ".bz2", ".xz", ".7z", ".jar", ".class", ".so", ".dylib", ".dll",
  ".exe", ".bin", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".mov",
  ".wav", ".pyc", ".o", ".a", ".db", ".sqlite", ".parquet", ".pkl", ".npy", ".onnx",
]);

const LANGUAGE_BY_EXT: Record<string, string> = {
  ".py": "python",
  ".js": "javascript",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".jsx": "javascript",
  ".ts": "typescript",
  ".tsx": "typescript",
  ".go": "go",
  ".rs": "rust",
  ".java": "java",
  ".rb": "ruby",
  ".php": "php",
  ".c": "c",
  ".h": "c",
  ".cpp": "cpp",
  ".hpp": "cpp",
  ".cs": "csharp",
  ".swift": "swift",
  ".kt": "kotlin",
  ".sh": "shell",
  ".bash": "shell",
  ".sql": "sql",
  ".md": "markdown",
  ".mdx": "markdown",
  ".yaml": "yaml",
  ".yml": "yaml",
  ".toml": "toml",
  ".json": "json",
  ".html": "html",
  ".css": "css",
};

const LANGUAGE_BY_NAME: Record<string, string> = {
  Dockerfile: "dockerfile",
  Makefile: "makefile",
  README: "markdown",
};

export function parseGitHubUrl(raw: string): RepoRef {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > 300) {
    throw new Error("Enter a public GitHub URL like https://github.com/owner/repo.");
  }
  if (/^(?!https:\/\/)(?:[a-z]+:)/i.test(trimmed)) {
    throw new Error("Only https://github.com/<owner>/<repo> URLs are allowed.");
  }
  if (trimmed.includes("://") && !/^https:\/\/(?:www\.)?github\.com\//i.test(trimmed)) {
    throw new Error("Only public GitHub repositories (https://github.com/owner/repo) are supported.");
  }

  const match = GITHUB_URL_RE.exec(trimmed);
  if (!match) {
    throw new Error("Could not parse GitHub repository URL. Expected https://github.com/owner/repo.");
  }
  const owner = match[1];
  const name = match[2];
  if (owner === "." || owner === ".." || name === "." || name === "..") {
    throw new Error("Invalid repository owner or name.");
  }
  return {
    owner,
    name,
    slug: `${owner}/${name}`,
    httpsUrl: `https://github.com/${owner}/${name}`,
  };
}

export function detectLanguage(path: string): string | null {
  const base = path.split("/").pop() ?? "";
  if (LANGUAGE_BY_NAME[base]) return LANGUAGE_BY_NAME[base];
  const dot = base.lastIndexOf(".");
  if (dot <= 0) return null;
  const ext = base.slice(dot).toLowerCase();
  return LANGUAGE_BY_EXT[ext] ?? null;
}

export function shouldSkipPath(path: string): boolean {
  const segments = path.split("/");
  const filename = segments[segments.length - 1] ?? "";

  for (let i = 0; i < segments.length - 1; i++) {
    const dir = segments[i];
    if (SKIP_DIRS.has(dir)) return true;
    if (dir.startsWith(".") && dir !== ".github") return true;
  }

  if (SKIP_EXACT_NAMES.has(filename)) return true;
  if (
    filename.startsWith(".env.") ||
    filename.endsWith(".min.js") ||
    filename.endsWith(".min.css") ||
    filename.endsWith(".map") ||
    filename.endsWith(".pb.go") ||
    filename.endsWith("_pb2.py") ||
    filename.endsWith("_pb2_grpc.py") ||
    filename.endsWith(".snap") ||
    filename.endsWith(".pem") ||
    filename.endsWith(".key") ||
    filename.endsWith(".p12") ||
    filename.endsWith(".pfx") ||
    filename.endsWith(".keystore") ||
    filename.startsWith("id_rsa") ||
    filename.startsWith("id_ed25519") ||
    /^credentials.*\.json$/i.test(filename)
  ) {
    return true;
  }

  const dot = filename.lastIndexOf(".");
  if (dot > 0) {
    const ext = filename.slice(dot).toLowerCase();
    if (BINARY_EXTS.has(ext)) return true;
  }

  const language = detectLanguage(path);
  if (language === null && (dot >= 0 || filename.startsWith("."))) {
    return true;
  }

  return false;
}

function looksMinified(text: string): boolean {
  const lines = text.split("\n");
  return text.length > 2000 && text.length / Math.max(lines.length, 1) > 300;
}

function filePriority(path: string): number {
  const lower = path.toLowerCase();
  if (/^readme(\.[a-z]+)?$/.test(lower)) return 0;
  if (/^(src|lib|app|pkg|internal|core)\//.test(lower)) return 1;
  if (/(^|\/)(test|tests|__tests__|spec|fixtures|evals|examples|docs)\//.test(lower)) return 4;
  if (lower.endsWith(".json") || lower.endsWith(".yaml") || lower.endsWith(".yml")) return 3;
  return 2;
}

function githubHeaders(): HeadersInit {
  const headers: Record<string, string> = {
    Accept: "application/vnd.github+json",
    "User-Agent": "RepoLens-Web/0.1",
  };
  if (process.env.GITHUB_TOKEN) {
    headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;
  }
  return headers;
}

interface GitHubRepoMeta {
  description: string | null;
  default_branch: string;
  private: boolean;
  size: number;
  html_url: string;
}

interface GitHubTreeEntry {
  path: string;
  type: string;
  size?: number;
}

async function fetchJson<T>(url: string, label: string): Promise<T> {
  const res = await fetch(url, {
    headers: githubHeaders(),
    signal: AbortSignal.timeout(12_000),
  });
  if (res.status === 404) {
    throw new Error(`Repository not found or private on GitHub (${label}).`);
  }
  if (res.status === 403 || res.status === 429) {
    const remaining = res.headers.get("x-ratelimit-remaining");
    if (remaining === "0") {
      throw new Error(
        "GitHub API rate limit reached for this server. Set GITHUB_TOKEN in Vercel env or run the local CLI."
      );
    }
    throw new Error(`GitHub refused the request (${res.status}).`);
  }
  if (!res.ok) {
    throw new Error(`GitHub request failed (${res.status}) while fetching ${label}.`);
  }
  return (await res.json()) as T;
}

export async function fetchSmallGitHubRepo(rawUrl: string): Promise<FetchedRepoBundle> {
  const ref = parseGitHubUrl(rawUrl);
  const meta = await fetchJson<GitHubRepoMeta>(
    `https://api.github.com/repos/${encodeURIComponent(ref.owner)}/${encodeURIComponent(ref.name)}`,
    ref.slug
  );

  if (meta.private) {
    throw new Error("RepoLens only indexes public GitHub repositories.");
  }
  // GitHub reports repo size in KB. Guard against massive monorepos early.
  if (meta.size > 150_000) {
    throw new Error(
      `${ref.slug} is too large for the browser playground (${Math.round(meta.size / 1024)} MB). Download the RepoLens CLI or Docker stack to index larger repositories locally.`
    );
  }

  const branch = meta.default_branch || "main";
  const commit = await fetchJson<{ sha: string }>(
    `https://api.github.com/repos/${encodeURIComponent(ref.owner)}/${encodeURIComponent(ref.name)}/commits/${encodeURIComponent(branch)}`,
    `branch ${branch}`
  );
  const sha = commit.sha;

  const treeRes = await fetchJson<{ tree: GitHubTreeEntry[]; truncated: boolean }>(
    `https://api.github.com/repos/${encodeURIComponent(ref.owner)}/${encodeURIComponent(ref.name)}/git/trees/${encodeURIComponent(sha)}?recursive=1`,
    "repository file tree"
  );

  const candidates = (treeRes.tree ?? []).filter(
    (entry) =>
      entry.type === "blob" &&
      entry.path &&
      (entry.size ?? 0) > 0 &&
      (entry.size ?? 0) <= BROWSER_MAX_FILE_BYTES &&
      !shouldSkipPath(entry.path)
  );

  if (candidates.length === 0) {
    throw new Error("No indexable source files were found in this repository.");
  }

  if (candidates.length > BROWSER_HARD_LIMIT_FILES) {
    throw new Error(
      `${ref.slug} has ${candidates.length.toLocaleString()} indexable files — beyond the browser playground limit. Download the CLI or Docker stack to index up to 5,000 files with PostgreSQL + pgvector.`
    );
  }

  // Prioritize README and primary source directories when capping for fast browser indexing.
  const ordered = [...candidates].sort((a, b) => {
    const pa = filePriority(a.path);
    const pb = filePriority(b.path);
    if (pa !== pb) return pa - pb;
    return a.path.localeCompare(b.path);
  });

  const selected = ordered.slice(0, BROWSER_MAX_FILES);
  const truncated = ordered.length > BROWSER_MAX_FILES || Boolean(treeRes.truncated);
  const skippedFiles = Math.max(0, ordered.length - selected.length);

  const files: FetchedFile[] = [];
  let totalBytes = 0;
  const concurrency = 12;

  for (let i = 0; i < selected.length; i += concurrency) {
    if (totalBytes >= BROWSER_MAX_TOTAL_BYTES) break;
    const batch = selected.slice(i, i + concurrency);
    const results = await Promise.all(
      batch.map(async (entry): Promise<FetchedFile | null> => {
        const rawFileUrl = `https://raw.githubusercontent.com/${encodeURIComponent(ref.owner)}/${encodeURIComponent(ref.name)}/${encodeURIComponent(sha)}/${entry.path
          .split("/")
          .map(encodeURIComponent)
          .join("/")}`;
        try {
          const res = await fetch(rawFileUrl, { signal: AbortSignal.timeout(10_000) });
          if (!res.ok) return null;
          const text = (await res.text()).replace(/\r\n/g, "\n");
          if (!text || text.includes("\0") || looksMinified(text)) return null;
          const sizeBytes = new TextEncoder().encode(text).byteLength;
          if (sizeBytes > BROWSER_MAX_FILE_BYTES) return null;
          const lineCount = text.endsWith("\n")
            ? text.split("\n").length - 1
            : text.split("\n").length;
          return {
            path: entry.path,
            language: detectLanguage(entry.path),
            sizeBytes,
            lineCount,
            content: text,
          };
        } catch {
          return null;
        }
      })
    );

    for (const file of results) {
      if (!file) continue;
      if (totalBytes + file.sizeBytes > BROWSER_MAX_TOTAL_BYTES) continue;
      totalBytes += file.sizeBytes;
      files.push(file);
    }
  }

  if (files.length === 0) {
    throw new Error("Could not download readable source files from this repository.");
  }

  files.sort((a, b) => a.path.localeCompare(b.path));

  return {
    owner: ref.owner,
    name: ref.name,
    slug: ref.slug,
    description: meta.description,
    defaultBranch: branch,
    commitSha: sha,
    shortSha: sha.slice(0, 7),
    githubUrl: meta.html_url || ref.httpsUrl,
    files,
    truncated,
    skippedFiles,
  };
}
