import { cookies, headers } from "next/headers";
import { NextResponse } from "next/server";
import { PLAYER_COOKIE } from "./constants";
import { ensurePlayer } from "./db";
import { rateLimit } from "./rate-limit";

export async function readPlayerId(): Promise<string> {
  const jar = await cookies();
  const existing = jar.get(PLAYER_COOKIE)?.value;
  const player = ensurePlayer(existing);
  return player.id;
}

export function withPlayerCookie(res: NextResponse, playerId: string): NextResponse {
  res.cookies.set(PLAYER_COOKIE, playerId, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 365,
  });
  return res;
}

export async function clientKey(playerId: string): Promise<string> {
  const h = await headers();
  const ip =
    h.get("x-forwarded-for")?.split(",")[0]?.trim() ||
    h.get("x-real-ip") ||
    "local";
  return `${playerId}:${ip}`;
}

export async function enforceRateLimit(
  playerId: string,
  bucket: string,
  limit = 20,
): Promise<NextResponse | null> {
  const key = `${bucket}:${await clientKey(playerId)}`;
  const result = rateLimit(key, { limit, windowMs: 60_000 });
  if (result.ok) return null;
  return NextResponse.json(
    { error: "Too many requests. Try again shortly." },
    {
      status: 429,
      headers: { "Retry-After": String(result.retryAfterSec) },
    },
  );
}

export function jsonOk<T>(body: T, playerId?: string, init?: ResponseInit): NextResponse {
  const res = NextResponse.json(body, init);
  if (playerId) withPlayerCookie(res, playerId);
  return res;
}
