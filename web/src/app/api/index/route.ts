import { metric } from "@vercel/functions";
import { buildRepoMap, chunkRepositoryFiles } from "@/lib/chunker";
import { fetchSmallGitHubRepo } from "@/lib/github";
import { clientIpFromHeaders, TokenBucketLimiter } from "@/lib/rate-limit";
import type { IndexedRepo } from "@/lib/types";

const indexLimiter = new TokenBucketLimiter(25);

export async function POST(request: Request) {
  const startedAt = performance.now();
  const ip = clientIpFromHeaders(request.headers);
  const rate = indexLimiter.check(ip);
  if (!rate.allowed) {
    metric("repolens.index.requests", 1, { outcome: "rate_limited" });
    return Response.json(
      { error: "Indexing rate limit reached. Try again in a moment." },
      { status: 429, headers: { "Retry-After": String(rate.retryAfterSec) } }
    );
  }

  let body: { url?: unknown };
  try {
    body = (await request.json()) as { url?: unknown };
  } catch {
    return Response.json({ error: "Invalid JSON request body." }, { status: 400 });
  }

  if (typeof body.url !== "string" || !body.url.trim()) {
    return Response.json({ error: "Please provide a public GitHub URL." }, { status: 422 });
  }

  try {
    const bundle = await fetchSmallGitHubRepo(body.url);
    const chunks = chunkRepositoryFiles(bundle.slug, bundle.files);
    const repoMap = buildRepoMap(bundle.slug, bundle.files, chunks);
    const fileLineCounts: Record<string, number> = {};
    let totalLines = 0;

    for (const file of bundle.files) {
      fileLineCounts[file.path] = file.lineCount;
      totalLines += file.lineCount;
    }

    const indexed: IndexedRepo = {
      owner: bundle.owner,
      name: bundle.name,
      slug: bundle.slug,
      description: bundle.description,
      defaultBranch: bundle.defaultBranch,
      commitSha: bundle.commitSha,
      shortSha: bundle.shortSha,
      githubUrl: bundle.githubUrl,
      fileCount: bundle.files.length,
      chunkCount: chunks.length,
      totalLines,
      truncated: bundle.truncated,
      skippedFiles: bundle.skippedFiles,
      repoMap,
      fileLineCounts,
      chunks,
      indexedAt: new Date().toISOString(),
    };

    metric("repolens.index.requests", 1, { outcome: "success" });
    metric("repolens.index.files", bundle.files.length);
    metric("repolens.index.duration_ms", performance.now() - startedAt, { outcome: "success" });

    return Response.json(indexed);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Failed to index repository.";
    metric("repolens.index.requests", 1, { outcome: "error" });
    metric("repolens.index.duration_ms", performance.now() - startedAt, { outcome: "error" });
    return Response.json({ error: message }, { status: 422 });
  }
}
