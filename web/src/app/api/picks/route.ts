import { route } from "@/lib/http";
import { submitPicks } from "@/lib/service";

export const POST = route("picks", 20, ({ store, playerId, body }) => submitPicks(store, playerId, body));
