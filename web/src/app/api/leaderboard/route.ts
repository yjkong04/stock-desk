import { route } from "@/lib/http";
import { getLeaderboard } from "@/lib/service";

export const dynamic = "force-dynamic";
export const GET = route("leaderboard", 120, ({ store, playerId }) => getLeaderboard(store, playerId));
