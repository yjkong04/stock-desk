import { route } from "@/lib/http";
import { trackEvent } from "@/lib/service";

export const POST = route("events", 60, ({ store, playerId, body }) => trackEvent(store, playerId, body));
