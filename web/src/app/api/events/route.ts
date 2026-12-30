import { recordEvent } from "@/lib/db";
import { jsonOk, readPlayerId } from "@/lib/http";
import { NextRequest, NextResponse } from "next/server";

export async function POST(req: NextRequest) {
  const playerId = await readPlayerId();
  let body: { event_name?: string; payload?: Record<string, unknown> };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }
  if (!body.event_name) {
    return NextResponse.json({ error: "event_name is required." }, { status: 400 });
  }
  try {
    const row = await recordEvent({
      playerId,
      eventName: body.event_name,
      payload: body.payload,
    });
    return jsonOk({ ok: true, event: row }, playerId);
  } catch (e) {
    return NextResponse.json(
      { error: e instanceof Error ? e.message : "Bad event." },
      { status: 400 },
    );
  }
}
