"use client";

import { useState } from "react";

type Props = {
  visible: boolean;
  onClaimed?: (handle: string) => void;
};

export function ClaimForm({ visible, onClaimed }: Props) {
  const [handle, setHandle] = useState("");
  const [email, setEmail] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!visible) return null;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    const res = await fetch("/api/claim", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handle, email: email || undefined }),
    });
    const data = await res.json();
    setBusy(false);
    if (!res.ok || data.error) {
      setMsg(data.error || "Could not save handle.");
      return;
    }
    setMsg(`Saved as @${data.player.handle}. Balance and streak are yours.`);
    onClaimed?.(data.player.handle);
  }

  return (
    <section className="animate-rise-delay border border-rule bg-white/70 p-5">
      <h2 className="font-display text-xl">Save your streak</h2>
      <p className="mt-1 text-sm text-mute">
        Optional — claim a handle after picks lock so your $10,000 balance and streak persist.
      </p>
      <form onSubmit={(e) => void submit(e)} className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
        <label className="flex-1 text-sm">
          Handle
          <input
            required
            value={handle}
            onChange={(e) => setHandle(e.target.value)}
            className="mt-1 w-full rounded border border-rule bg-white px-3 py-2"
            placeholder="your_name"
          />
        </label>
        <label className="flex-1 text-sm">
          Email (optional)
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded border border-rule bg-white px-3 py-2"
            placeholder="you@example.com"
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-accent px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          Claim
        </button>
      </form>
      {msg ? <p className="mt-3 text-sm text-mute">{msg}</p> : null}
    </section>
  );
}
