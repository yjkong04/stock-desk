import { route } from "@/lib/http";
import { claimPlayer } from "@/lib/service";

export const POST = route("claim", 10, ({ store, playerId, body }) => claimPlayer(store, playerId, body));
