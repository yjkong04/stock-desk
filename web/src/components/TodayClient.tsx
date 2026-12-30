"use client";

import { useEffect, useMemo, useState } from "react";
import { Choice, DEFAULT_ALLOCATION_PCT } from "@/lib/constants";
import type { TodayPayload } from "@/lib/db";
import { ClaimForm } from "./ClaimForm";
import { SlateCardView } from "./SlateCardView";
import { YesterdayVerdict } from "./YesterdayVerdict";

type Props = {
  initial: TodayPayload;
};

export function TodayClient({ initial }: Props) {
  const today = initial.today;

  useEffect(() => {
    void fetch("/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_name: "page_view", payload: { path: "/" } }),
    });
  }, []);
  const [choices, setChoices] = useState<Record<string, Choice>>(() => {
    const out: Record<string, Choice> = {};
    for (const p of today?.player_picks ?? []) out[p.ticker] = p.choice;
    return out;
  });
  const [allocs, setAllocs] = useState<Record<string, number>>(() => {
    const out: Record<string, number> = {};
    for (const c of today?.cards ?? []) {
      const existing = today?.player_picks?.find((p) => p.ticker === c.ticker);
      out[c.ticker] = existing?.allocation_pct ?? DEFAULT_ALLOCATION_PCT;
    }
    return out;
  });
  const [status, setStatus] = useState<string | null>(
    today?.player_picks ? "Picks already locked for today." : null,
  );
  const [locked, setLocked] = useState(Boolean(today?.player_picks) || Boolean(today?.locked));
  const [showClaim, setShowClaim] = useState(Boolean(today?.player_picks));

  const total = useMemo(
    () => Object.values(allocs).reduce((s, n) => s + n, 0),
    [allocs],
  );
  const remainder = Math.max(0, 100 - total);
  const equity = initial.balances.you;

  async function lockPicks() {
    if (!today) return;
    setStatus(null);
    const picks = today.cards.map((c) => ({
      ticker: c.ticker,
      choice: choices[c.ticker] ?? "hold",
      allocation_pct: allocs[c.ticker] ?? 0,
    }));
    if (picks.some((p) => !choices[p.ticker])) {
      setStatus("Choose Beat or Trail on every card (or leave as hold by locking without a tap — remainder tracks the S&P 500).");
    }
    const res = await fetch("/api/picks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slate_id: today.slate_id, picks }),
    });
    const data = await res.json();
    if (!res.ok || data.error) {
      setStatus(data.error || "Could not lock picks.");
      return;
    }
    setLocked(true);
    setShowClaim(true);
    setStatus(
      `Locked. ${data.remainder_pct}% tracks the S&P 500. Come back after the next open for the verdict.`,
    );
  }

  return (
    <div className="space-y-8">
      <section className="animate-rise">
        <div className="h-1 w-24 bg-accent animate-rule" />
        <h1 className="mt-4 font-display text-4xl leading-tight text-ink md:text-5xl">
          {initial.hook}
        </h1>
        <p className="mt-3 max-w-2xl text-base text-mute md:text-lg">
          Five companies. Beat or trail the S&P 500 by the next open. Default 20% per pick
          ($
          {(initial.starting_balance * 0.2).toLocaleString("en-US")} on day one). Play before
          signup — claim a handle after you lock.
        </p>
        {initial.mode === "demo" ? (
          <p className="mt-2 text-xs uppercase tracking-wide text-mute">
            Local preview mode · seeded fixtures
          </p>
        ) : null}
      </section>

      {initial.yesterday ? <YesterdayVerdict verdict={initial.yesterday} /> : null}

      {today ? (
        <section className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="font-display text-2xl">Today’s slate</h2>
              <p className="text-sm text-mute">
                Session {today.session_date} · Day {today.day_number} · Locks{" "}
                {new Date(today.locks_at).toLocaleString("en-US", { timeZone: "America/New_York" })}{" "}
                ET
              </p>
            </div>
            <div className="font-mono text-sm">
              <span className="text-mute">Allocated</span> {total}%{" "}
              <span className="text-mute">· S&P 500 remainder</span> {remainder}%{" "}
              <span className="text-mute">·</span> $
              {Math.round((equity * remainder) / 100).toLocaleString("en-US")}
            </div>
          </div>

          {total > 100 ? (
            <p className="text-sm font-medium text-trail">
              Total allocation {total}% exceeds 100%. Reduce a slider before locking.
            </p>
          ) : null}

          <div className="grid gap-4">
            {today.cards.map((card) => (
              <SlateCardView
                key={card.ticker}
                card={card}
                choice={choices[card.ticker] ?? null}
                allocation={allocs[card.ticker] ?? DEFAULT_ALLOCATION_PCT}
                equity={equity}
                disabled={locked}
                onChoice={(c) => setChoices((prev) => ({ ...prev, [card.ticker]: c }))}
                onAllocation={(pct) =>
                  setAllocs((prev) => ({ ...prev, [card.ticker]: pct }))
                }
              />
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={locked || total > 100}
              onClick={() => void lockPicks()}
              className="rounded bg-ink px-5 py-2.5 text-sm font-semibold text-white hover:bg-accent disabled:opacity-40"
            >
              Lock today’s picks
            </button>
            {status ? <p className="text-sm text-mute">{status}</p> : null}
          </div>
        </section>
      ) : (
        <p className="text-mute">No slate published for today.</p>
      )}

      <ClaimForm visible={showClaim && !initial.player.handle} />
    </div>
  );
}
