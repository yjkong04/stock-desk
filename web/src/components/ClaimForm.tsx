"use client";
import { useState } from "react";
import { api } from "@/lib/client";

export function ClaimForm({ onClaimed }: { onClaimed: (handle: string) => void }) {
  const [handle, setHandle] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api<{ player: { handle: string } }>("/api/claim", { handle, email: email || undefined });
      onClaimed(r.player.handle);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <section className="panel border-accent">
      <h2 className="font-display text-xl font-semibold">Save your balance and streak</h2>
      <p className="mt-1 text-sm text-mute">Optional. Claim a handle to appear by name on the weekly leaderboard.</p>
      <form onSubmit={submit} className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <label className="text-sm font-medium">
          Handle
          <input required value={handle} onChange={(e) => setHandle(e.target.value)} maxLength={20} autoComplete="username"
            className="mt-1 block min-h-11 w-full rounded border border-rule px-3 font-normal" placeholder="your_handle" />
        </label>
        <label className="text-sm font-medium">
          Email (optional)
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email"
            className="mt-1 block min-h-11 w-full rounded border border-rule px-3 font-normal" placeholder="you@example.com" />
        </label>
        <button type="submit" disabled={busy} className="btn">Claim handle</button>
      </form>
      {error && <p role="alert" className="mt-3 text-sm text-trail">{error}</p>}
    </section>
  );
}
