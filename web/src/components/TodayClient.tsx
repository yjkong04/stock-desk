"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { api } from "@/lib/client";
import { BENCHMARK_LABEL, Choice, DEFAULT_ALLOCATION_PCT } from "@/lib/constants";
import { formatDate, formatDollars, formatLock } from "@/lib/game";
import type { TodayPayload } from "@/lib/service";
import type { StoredPick } from "@/lib/store";
import { Balances } from "./Balances";
import { ClaimForm } from "./ClaimForm";
import { DemoBanner } from "./DemoBanner";
import { Rules } from "./Rules";
import { SlateCardView } from "./SlateCardView";
import { Recap, YesterdayVerdict } from "./YesterdayVerdict";

export function TodayClient({ initial }: { initial: TodayPayload }) {
  const today = initial.today;
  const cards = today?.cards ?? [];
  const [locked, setLocked] = useState<StoredPick[] | null>(today?.player_picks ?? null);
  const [choices, setChoices] = useState<Record<string, Choice | null>>({});
  const [allocs, setAllocs] = useState<Record<string, number>>(() => Object.fromEntries(cards.map((c) => [c.ticker, DEFAULT_ALLOCATION_PCT])));
  const [handle, setHandle] = useState(initial.player.handle);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const doneRef = useRef<HTMLDivElement>(null);

  const equity = initial.balances.you;
  const closed = Boolean(locked) || Boolean(today?.locked);
  const chosen = cards.filter((c) => choices[c.ticker]);
  // Only picked cards use the budget, matching what the server receives.
  const total = locked
    ? locked.reduce((s, p) => s + p.allocation_pct, 0)
    : chosen.reduce((s, c) => s + allocs[c.ticker], 0);
  const remainder = 100 - total;
  const sample = initial.mode === "demo";

  async function lock() {
    if (!today) return;
    setBusy(true);
    setError("");
    try {
      const r = await api<{ picks: StoredPick[] }>("/api/picks", {
        slate_id: today.slate_id,
        picks: chosen.map((c) => ({ ticker: c.ticker, choice: choices[c.ticker], allocation_pct: allocs[c.ticker] })),
      });
      setLocked(r.picks);
      requestAnimationFrame(() => doneRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {sample && <DemoBanner returning={initial.player.has_played} />}
      <div className="space-y-8">
        <section>
          <h1 className="font-display text-4xl font-bold leading-tight tracking-tight sm:text-5xl">{initial.hook}</h1>
          <p className="mt-3 text-mute">
            Five companies a day. $10,000 in simulated money. Call whether each one beats the {BENCHMARK_LABEL} by the next open.
          </p>
        </section>

        {initial.yesterday ? <YesterdayVerdict v={initial.yesterday} /> : initial.recap && <Recap r={initial.recap} />}
        <Balances balances={initial.balances} streak={initial.streak} />
        {!initial.player.has_played && !locked && (
          <div className="flex flex-wrap gap-2">
            {today && !today.locked && <a href="#slate" className="btn">Play today&apos;s slate</a>}
            <Link href="/practice" className="btn-quiet">Try a 60-second practice round</Link>
          </div>
        )}

        <div ref={doneRef} className="scroll-mt-4 space-y-4 empty:hidden">
          {locked && (
            <div role="status" className="rounded-md border border-beat bg-beat/5 p-4 text-sm">
              <strong>Picks locked{handle ? `, @${handle}` : ""}.</strong> {remainder}% unallocated tracks the {BENCHMARK_LABEL}.
              Results arrive after the close of the following session.
            </div>
          )}
          {!locked && handle && <p className="text-sm text-mute">Playing as <strong className="text-ink">@{handle}</strong></p>}
          {!handle && (locked || initial.player.has_played) && <ClaimForm onClaimed={setHandle} />}
        </div>

        {today ? (
          <section id="slate" className="scroll-mt-4 space-y-4">
            <div>
              <p className="eyebrow">Day {today.day_number} · {formatDate(today.session_date)}</p>
              <h2 className="font-display text-3xl font-semibold">Today&apos;s slate</h2>
              <p className="text-sm text-mute">
                {today.locked ? `Locked at ${formatLock(today.locks_at)}. The next slate opens after the close.` : `Picks lock ${formatLock(today.locks_at)}.`}
              </p>
            </div>
            {cards.map((card) => {
              const mine = locked?.find((p) => p.ticker === card.ticker);
              return (
                <SlateCardView key={card.ticker} card={card} equity={equity} remainder={remainder} disabled={closed} sample={sample}
                  choice={locked ? (mine && mine.choice !== "hold" ? mine.choice : null) : (choices[card.ticker] ?? null)}
                  allocation={mine?.allocation_pct ?? allocs[card.ticker]}
                  onChoice={(c) => setChoices((s) => ({ ...s, [card.ticker]: c }))}
                  onAllocation={(v) => setAllocs((s) => ({ ...s, [card.ticker]: v }))} />
              );
            })}
            {!closed && (
              <div className="sticky bottom-0 z-10 -mx-4 border-t-2 border-ink bg-white px-4 py-2 sm:mx-0 sm:py-3 sm:rounded-t-md sm:border-x">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm" aria-live="polite">
                    <p>
                      <span className="num font-semibold">{total}%</span> staked
                      {remainder >= 0 && <> · <span className="num font-semibold">{remainder}%</span> ({formatDollars((equity * remainder) / 100)}) left in {BENCHMARK_LABEL}</>}
                    </p>
                    {remainder < 0 ? (
                      <p role="alert" className="font-semibold text-trail">Total is {total}%. Lower your stakes to 100% or less.</p>
                    ) : chosen.length === 0 ? (
                      <p className="text-xs text-mute">Choose Beat or Trail on at least one card.</p>
                    ) : chosen.length < cards.length ? (
                      <p className="text-xs text-mute">Unpicked cards track the {BENCHMARK_LABEL}.</p>
                    ) : (
                      <p className="text-xs text-mute">Picks can&apos;t be changed after locking.</p>
                    )}
                  </div>
                  <div className="flex gap-2">
                    {remainder < 0 && (
                      <button type="button" className="btn-quiet" onClick={() => setAllocs(Object.fromEntries(cards.map((c) => [c.ticker, DEFAULT_ALLOCATION_PCT])))}>Reset all to 20%</button>
                    )}
                    <button type="button" className="btn" disabled={busy || remainder < 0 || chosen.length === 0} onClick={lock}>
                      {busy ? "Locking…" : "Lock picks"}
                    </button>
                  </div>
                </div>
                {error && <p role="alert" className="mt-2 text-sm text-trail">{error}</p>}
              </div>
            )}
          </section>
        ) : (
          <section className="panel">
            <h2 className="font-display text-2xl font-semibold">No slate yet</h2>
            <p className="mt-1 text-mute">A new slate is published after each trading day closes.</p>
            <Link href="/practice" className="btn mt-4">Play a practice round</Link>
          </section>
        )}
        <Rules />
      </div>
    </>
  );
}
