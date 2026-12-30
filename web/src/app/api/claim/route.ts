import { claimPlayer, recordEvent } from "@/lib/db";
import { enforceRateLimit, jsonOk, readPlayerId } from "@/lib/http";
import { NextRequest, NextResponse } from "next/server";

export async function POST(req: NextRequest) {
  const playerId = await readPlayerId();
  const limited = await enforceRateLimit(playerId, "claim", 10);
  if (limited) return limited;

  let body: { handle?: string; email?: string };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }
  if (!body.handle) {
    return NextResponse.json({ error: "handle is required." }, { status: 400 });
  }
  const result = await claimPlayer({
    playerId,
    handle: body.handle,
    email: body.email ?? null,
  });
  if (!result.ok) {
    return jsonOk({ error: result.error }, playerId, { status: 400 });
  }
  await recordEvent({
    playerId,
    eventName: "handle_claimed",
    payload: { handle: result.player.handle },
  });
  return jsonOk({ ok: true, player: result.player }, playerId);
}
