import { Choice } from "@/lib/constants";
import { lockPicks, recordEvent } from "@/lib/db";
import { enforceRateLimit, jsonOk, readPlayerId } from "@/lib/http";
import { NextRequest, NextResponse } from "next/server";

type Body = {
  slate_id: number;
  picks: Array<{ ticker: string; choice: Choice; allocation_pct: number }>;
};

export async function POST(req: NextRequest) {
  const playerId = await readPlayerId();
  const limited = await enforceRateLimit(playerId, "picks", 15);
  if (limited) return limited;

  let body: Body;
  try {
    body = (await req.json()) as Body;
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }
  if (!body?.slate_id || !Array.isArray(body.picks)) {
    return NextResponse.json({ error: "slate_id and picks are required." }, { status: 400 });
  }

  const result = await lockPicks({
    playerId,
    slateId: Number(body.slate_id),
    picks: body.picks.map((p) => ({
      ticker: String(p.ticker),
      choice: p.choice,
      allocation_pct: Number(p.allocation_pct),
    })),
  });
  if (!result.ok) {
    return jsonOk({ error: result.error }, playerId, { status: 400 });
  }

  const changedDefaults = result.picks.some((p) => p.allocation_pct !== 20);
  await recordEvent({
    playerId,
    eventName: "picks_locked",
    payload: {
      slate_id: body.slate_id,
      allocation_pcts: result.picks.map((p) => p.allocation_pct),
      changed_defaults: changedDefaults,
      remainder_pct: result.remainder_pct,
    },
  });

  return jsonOk(
    {
      ok: true,
      picks: result.picks,
      remainder_pct: result.remainder_pct,
      message: `Picks locked. Unallocated remainder tracks the S&P 500.`,
    },
    playerId,
  );
}
