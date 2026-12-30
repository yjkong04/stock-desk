/**
 * Anonymous identity. The cookie holds a random 256-bit token and the stored player id is a one-way
 * hash of it, so knowing a player id (from the database or a log) is not enough to act as that player.
 * Uses Web Crypto so middleware and route handlers share it.
 */
const TOKEN = /^[0-9a-f]{64}$/;

export const isSessionToken = (v: string | undefined | null): v is string => Boolean(v && TOKEN.test(v));

const hex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

export function newSessionToken(): string {
  return hex(crypto.getRandomValues(new Uint8Array(32)));
}

export async function playerIdFor(token: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`stockdesk-player:${token}`));
  const h = hex(new Uint8Array(digest).slice(0, 16));
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export const cookieOptions = (secure: boolean) => ({
  httpOnly: true,
  sameSite: "lax" as const,
  secure,
  path: "/",
  maxAge: 60 * 60 * 24 * 365,
});
