import { NextRequest, NextResponse } from "next/server";
import { PLAYER_COOKIE } from "./lib/constants";
import { cookieOptions, isSessionToken, newSessionToken } from "./lib/session";

/** Gives every first-time visitor an anonymous session before the page renders. */
export function middleware(req: NextRequest) {
  if (isSessionToken(req.cookies.get(PLAYER_COOKIE)?.value)) return NextResponse.next();
  const token = newSessionToken();
  req.cookies.set(PLAYER_COOKIE, token);
  const res = NextResponse.next({ request: { headers: req.headers } });
  res.cookies.set(PLAYER_COOKIE, token, cookieOptions(req.nextUrl.protocol === "https:"));
  return res;
}

export const config = { matcher: ["/", "/practice", "/scoreboard"] };
