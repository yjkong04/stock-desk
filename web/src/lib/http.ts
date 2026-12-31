import { NextResponse } from "next/server";
import { PLAYER_COOKIE } from "./constants";
import { getStore } from "./db";
import { rateLimit } from "./rate-limit";
import { GameError } from "./service";
import { cookieOptions, isSessionToken, newSessionToken, playerIdFor } from "./session";
import type { Store } from "./store";

const MAX_BODY = 8_000;

function readCookie(req: Request): string | null {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const [k, v] = part.trim().split("=");
    if (k === PLAYER_COOKIE && isSessionToken(v)) return v;
  }
  return null;
}

/** Forwarded addresses are trusted only on Vercel, which overwrites them. Elsewhere clients share one bucket. */
function clientIp(req: Request): string {
  if (!process.env.VERCEL) return "local";
  return req.headers.get("x-real-ip") || req.headers.get("x-forwarded-for")?.split(",")[0].trim() || "unknown";
}

function crossSite(req: Request): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? new URL(req.url).host;
  try {
    return new URL(origin).host !== host;
  } catch {
    return true;
  }
}

async function readBody(req: Request): Promise<Record<string, unknown>> {
  if (crossSite(req)) throw new GameError("Cross-site requests are not allowed.", 403);
  if (Number(req.headers.get("content-length") ?? 0) > MAX_BODY) throw new GameError("Request body is too large.", 413);
  const text = await req.text();
  if (text.length > MAX_BODY) throw new GameError("Request body is too large.", 413);
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    throw new GameError("Invalid JSON body.");
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new GameError("Body must be a JSON object.");
  return body as Record<string, unknown>;
}

type Ctx = { store: Store; playerId: string; body: Record<string, unknown>; newPlayer: () => Promise<string> };

/** Wraps a route: session cookie, per-player, per-IP and per-instance limits, JSON parsing, error mapping. */
export function route(name: string, limit: number, handler: (ctx: Ctx) => unknown) {
  return async (req: Request) => {
    const existing = readCookie(req);
    let token = existing ?? newSessionToken();
    let res: NextResponse;
    try {
      const playerId = await playerIdFor(token);
      // The IP limit is looser because many players share one network. The instance cap bounds total load.
      const limits: [string, number][] = [
        [`${name}:p:${playerId}`, limit],
        [`${name}:ip:${clientIp(req)}`, limit * 10],
        [`${name}:all`, limit * 100],
      ];
      for (const [key, max] of limits) {
        const r = rateLimit(key, { limit: max });
        if (!r.ok) {
          return NextResponse.json(
            { error: "Too many requests. Try again shortly." },
            { status: 429, headers: { "Retry-After": String(r.retryAfterSec) } },
          );
        }
      }
      const body = req.method === "POST" ? await readBody(req) : {};
      const newPlayer = () => playerIdFor((token = newSessionToken()));
      res = NextResponse.json(await handler({ store: getStore(), playerId, body, newPlayer }));
    } catch (e) {
      token = existing ?? token;
      if (e instanceof GameError) {
        res = NextResponse.json({ error: e.message }, { status: e.status });
      } else {
        console.error(`[stockdesk] ${name} failed:`, e instanceof Error ? e.message : e);
        res = NextResponse.json({ error: "Something went wrong. Try again." }, { status: 500 });
      }
    }
    res.headers.set("Cache-Control", "no-store");
    if (token !== existing) {
      const secure = (req.headers.get("x-forwarded-proto") ?? new URL(req.url).protocol).startsWith("https");
      res.cookies.set(PLAYER_COOKIE, token, cookieOptions(secure));
    }
    return res;
  };
}
