import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/lib/client";

afterEach(() => vi.unstubAllGlobals());

it("gives up on a stalled request", async () => {
  vi.stubGlobal("fetch", (_: string, init: RequestInit) =>
    new Promise((_, reject) => init.signal!.addEventListener("abort", () => reject(new Error("aborted")))));
  await expect(api("/api/practice", {}, 20)).rejects.toThrow(/too long/);
});

it("gives up on a stalled response body", async () => {
  vi.stubGlobal("fetch", async (_: string, init: RequestInit) => ({
    ok: true,
    json: () => new Promise((_, reject) => init.signal!.addEventListener("abort", () => reject(new Error("aborted")))),
  }));
  await expect(api("/api/practice", {}, 20)).rejects.toThrow(/too long/);
});

it("returns data and surfaces server errors", async () => {
  vi.stubGlobal("fetch", async () => Response.json({ ok: true }));
  await expect(api("/x", {}, 1000)).resolves.toEqual({ ok: true });
  vi.stubGlobal("fetch", async () => Response.json({ error: "Nope" }, { status: 400 }));
  await expect(api("/x", {})).rejects.toThrow("Nope");
});
