import { route } from "@/lib/http";
import { getToday } from "@/lib/service";

export const dynamic = "force-dynamic";
export const GET = route("today", 120, ({ store, playerId }) => getToday(store, playerId));
