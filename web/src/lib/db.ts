/** Postgres when DATABASE_URL is set; otherwise a seeded in-memory preview store. */
import { MemoryStore } from "./memory-store";
import { PgStore } from "./pg-store";
import type { Store } from "./store";

const g = globalThis as { __stockdeskStore?: Store };

export function getStore(): Store {
  if (!g.__stockdeskStore) {
    const url = process.env.DATABASE_URL?.trim();
    if (url) {
      g.__stockdeskStore = new PgStore(url);
    } else {
      console.info("[stockdesk] Local preview mode: DATABASE_URL is unset, using the in-memory seeded store.");
      g.__stockdeskStore = new MemoryStore();
    }
  }
  return g.__stockdeskStore;
}

/** Test hook. */
export function setStore(store: Store | undefined) {
  g.__stockdeskStore = store;
}
