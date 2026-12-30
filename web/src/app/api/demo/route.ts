import { route } from "@/lib/http";
import type { MemoryStore } from "@/lib/memory-store";
import { GameError } from "@/lib/service";

/** Local preview only: switch between a new visitor and a sample returning player. */
export const POST = route("demo", 20, async ({ store, playerId, body, newPlayer }) => {
  // Checked by mode: Next can load this module twice, which breaks instanceof.
  if (store.mode !== "demo") throw new GameError("Not found.", 404);
  const demo = store as MemoryStore;
  demo.forget(playerId);
  const id = await newPlayer();
  if (body.as === "returning") demo.seedHistory(id);
  return { ok: true };
});
