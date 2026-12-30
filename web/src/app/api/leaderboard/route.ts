import { getLeaderboard } from "@/lib/db";
import { jsonOk, readPlayerId } from "@/lib/http";

export async function GET() {
  const playerId = await readPlayerId();
  const board = await getLeaderboard();
  return jsonOk(board, playerId);
}
