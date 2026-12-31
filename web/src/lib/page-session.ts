import { cookies } from "next/headers";
import { PLAYER_COOKIE } from "./constants";
import { isSessionToken, newSessionToken, playerIdFor } from "./session";

/** Player id for a server-rendered page. Middleware has already set the cookie. */
export async function pagePlayerId(): Promise<string> {
  const token = (await cookies()).get(PLAYER_COOKIE)?.value;
  return playerIdFor(isSessionToken(token) ? token : newSessionToken());
}
