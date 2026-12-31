"use client";
import { useState } from "react";
import { api } from "@/lib/client";

export function DemoBanner({ returning }: { returning: boolean }) {
  const [busy, setBusy] = useState(false);
  async function go(as: string) {
    setBusy(true);
    await api("/api/demo", { as }).catch(() => undefined);
    window.location.assign("/");
  }
  return (
    <aside className="mb-6 flex flex-wrap items-center justify-between gap-2 rounded border border-dashed border-mute/50 px-3 py-2 text-xs text-mute">
      <span>
        <strong className="text-ink">Local preview.</strong> Real historical prices, sample calls. Nothing is saved permanently.
      </span>
      <button type="button" disabled={busy} className="font-semibold text-accent underline" onClick={() => go(returning ? "new" : "returning")}>
        {returning ? "Start over as a new visitor" : "Preview as a returning player"}
      </button>
    </aside>
  );
}
