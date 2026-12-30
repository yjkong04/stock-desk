import { Choice } from "@/lib/constants";
import { publicPracticeCards, recordEvent, settlePracticePick } from "@/lib/db";
import { jsonOk, readPlayerId } from "@/lib/http";
import { NextRequest, NextResponse } from "next/server";

export async function GET() {
  const playerId = await readPlayerId();
  await recordEvent({ playerId, eventName: "practice_started", payload: {} });
  return jsonOk(
    {
      seconds: 60,
      separate_from_live: true,
      note: "Practice is separate from your live $10,000 balance.",
      benchmark: "S&P 500",
      cards: publicPracticeCards(),
    },
    playerId,
  );
}

export async function POST(req: NextRequest) {
  const playerId = await readPlayerId();
  let body: { card_id?: string; choice?: Choice; completed?: boolean };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }
  if (body.completed) {
    await recordEvent({ playerId, eventName: "practice_completed", payload: {} });
    return jsonOk({ ok: true }, playerId);
  }
  if (!body.card_id || !body.choice) {
    return NextResponse.json({ error: "card_id and choice are required." }, { status: 400 });
  }
  if (body.choice !== "beat" && body.choice !== "trail") {
    return NextResponse.json(
      { error: "Practice choice must be beat or trail." },
      { status: 400 },
    );
  }
  try {
    const result = await settlePracticePick({
      cardId: body.card_id,
      choice: body.choice,
    });
    return jsonOk({ ok: true, result }, playerId);
  } catch (e) {
    return NextResponse.json(
      { error: e instanceof Error ? e.message : "Practice settle failed." },
      { status: 400 },
    );
  }
}
