import { getToday } from "@/lib/db";
import { jsonOk, readPlayerId } from "@/lib/http";

export async function GET() {
  const playerId = await readPlayerId();
  const payload = await getToday(playerId);
  return jsonOk(payload, playerId);
}
