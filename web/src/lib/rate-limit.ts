/** Fixed-window limiter held in process memory, so each server instance counts separately. */

type Bucket = { count: number; resetAt: number };
const MAX_BUCKETS = 10_000;

const g = globalThis as { __stockdeskLimits?: Map<string, Bucket> };
const buckets = (g.__stockdeskLimits ??= new Map<string, Bucket>());

export function rateLimit(
  key: string,
  { limit = 30, windowMs = 60_000 }: { limit?: number; windowMs?: number } = {},
): { ok: true } | { ok: false; retryAfterSec: number } {
  const now = Date.now();
  const existing = buckets.get(key);
  if (!existing || existing.resetAt <= now) {
    if (buckets.size >= MAX_BUCKETS) {
      for (const [k, b] of buckets) if (b.resetAt <= now) buckets.delete(k);
      if (buckets.size >= MAX_BUCKETS) buckets.delete(buckets.keys().next().value!);
    }
    buckets.set(key, { count: 1, resetAt: now + windowMs });
    return { ok: true };
  }
  if (existing.count >= limit) {
    return { ok: false, retryAfterSec: Math.max(1, Math.ceil((existing.resetAt - now) / 1000)) };
  }
  existing.count += 1;
  return { ok: true };
}

export function _resetRateLimits(): void {
  buckets.clear();
}
