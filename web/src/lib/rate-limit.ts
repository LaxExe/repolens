interface Bucket {
  tokens: number;
  updatedAt: number;
}

export class TokenBucketLimiter {
  private buckets = new Map<string, Bucket>();
  private readonly capacity: number;
  private readonly refillPerMs: number;

  constructor(perHour: number) {
    this.capacity = perHour;
    this.refillPerMs = perHour / (60 * 60 * 1000);
  }

  check(key: string): { allowed: boolean; retryAfterSec: number } {
    const now = Date.now();
    // Keep memory bounded across long-lived Fluid Compute instances.
    if (this.buckets.size > 2000) {
      for (const [k, b] of this.buckets) {
        if (now - b.updatedAt > 60 * 60 * 1000) {
          this.buckets.delete(k);
        }
      }
    }

    const existing = this.buckets.get(key);
    let tokens = this.capacity;
    if (existing) {
      tokens = Math.min(
        this.capacity,
        existing.tokens + (now - existing.updatedAt) * this.refillPerMs
      );
    }

    if (tokens >= 1) {
      this.buckets.set(key, { tokens: tokens - 1, updatedAt: now });
      return { allowed: true, retryAfterSec: 0 };
    }

    const needed = 1 - tokens;
    const retryAfterSec = Math.max(1, Math.ceil(needed / this.refillPerMs / 1000));
    this.buckets.set(key, { tokens, updatedAt: now });
    return { allowed: false, retryAfterSec };
  }
}

export function clientIpFromHeaders(headers: Headers): string {
  const forwarded = headers.get("x-forwarded-for");
  if (forwarded) {
    const first = forwarded.split(",")[0]?.trim();
    if (first) return first;
  }
  return headers.get("x-real-ip") ?? "local";
}
