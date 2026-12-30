"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, track } from "@/lib/client";
import { BENCHMARK_LABEL, PRACTICE_SECONDS, SLATE_SIZE } from "@/lib/constants";
import { formatDate, formatDollars, formatPct, formatSignedDollars } from "@/lib/game";
import type { PracticeResult, PracticeRound } from "@/lib/practice";

type Card = PracticeRound["cards"][number];
// Bounds every practice request, including the wait for an answer in flight at the deadline.
const REQUEST_TIMEOUT_MS = 5000;

function Chart({ card }: { card: Card }) {
  const all = [...card.stock, ...card.sp500];
  const lo = Math.min(...all);
  const span = Math.max(...all) - lo || 1;
  const line = (xs: number[]) => xs.map((v, i) => `${(i / (xs.length - 1)) * 400},${110 - ((v - lo) / span) * 100}`).join(" ");
  const move = (xs: number[]) => xs[xs.length - 1] / xs[0] - 1;
  return (
    <figure className="mt-4">
      <svg viewBox="0 0 400 120" preserveAspectRatio="none" className="h-40 w-full" role="img"
        aria-label={`Over the prior ${card.stock.length - 1} sessions this stock moved ${formatPct(move(card.stock))} and the ${BENCHMARK_LABEL} moved ${formatPct(move(card.sp500))}.`}>
        <polyline points={line(card.sp500)} fill="none" stroke="#5c6570" strokeWidth="2" strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />
        <polyline points={line(card.stock)} fill="none" stroke="#0b5fff" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-mute">
        <span><span className="font-semibold text-accent">━ This stock</span> {formatPct(move(card.stock))}</span>
        <span><span className="font-semibold">┅ {BENCHMARK_LABEL}</span> {formatPct(move(card.sp500))}</span>
        <span>Prior {card.stock.length - 1} sessions, historical</span>
      </figcaption>
    </figure>
  );
}

export function PracticeClient() {
  const [round, setRound] = useState<PracticeRound | null>(null);
  const [results, setResults] = useState<PracticeResult[]>([]);
  const [index, setIndex] = useState(0);
  const [left, setLeft] = useState(PRACTICE_SECONDS);
  const [phase, setPhase] = useState<"intro" | "play" | "done">("intro");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const deadline = useRef(0);
  const finished = useRef(false);
  const latest = useRef<PracticeResult[]>([]);
  const inFlight = useRef(false);

  const finish = useCallback((timedOut: boolean) => {
    if (finished.current) return;
    finished.current = true;
    const r = latest.current;
    track("practice_completed", { answered: r.length, correct: r.filter((x) => x.correct).length, timed_out: timedOut && r.length < SLATE_SIZE });
    setPhase("done");
  }, []);

  useEffect(() => {
    if (phase !== "play") return;
    const id = setInterval(() => {
      const s = Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000));
      setLeft(s);
      // An answer given in time still counts; pick() ends the round once it lands.
      if (s === 0 && !inFlight.current) finish(true);
    }, 250);
    return () => clearInterval(id);
  }, [phase, finish]);

  async function start() {
    setBusy(true);
    setError("");
    try {
      const r = await api<PracticeRound>("/api/practice", undefined, REQUEST_TIMEOUT_MS);
      latest.current = [];
      finished.current = false;
      deadline.current = Date.now() + r.seconds * 1000;
      setRound(r);
      setResults([]);
      setIndex(0);
      setLeft(r.seconds);
      setPhase("play");
      track("practice_started");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function pick(choice: "beat" | "trail") {
    if (!round || inFlight.current || finished.current) return;
    if (Date.now() >= deadline.current) return finish(true);
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      const { result } = await api<{ result: PracticeResult }>("/api/practice", { card_id: round.cards[index].id, choice }, REQUEST_TIMEOUT_MS);
      latest.current = [...latest.current, result];
      setResults(latest.current);
    } catch (e) {
      setError(`${(e as Error).message} That answer wasn't counted.`);
    } finally {
      inFlight.current = false;
      setBusy(false);
      if (Date.now() >= deadline.current) finish(true);
    }
  }

  const correct = results.filter((r) => r.correct).length;
  const dollars = results.reduce((s, r) => s + r.dollar_vs_sp500, 0);
  const card = round?.cards[index];
  const shown = results[index];

  return (
    <div className="space-y-6">
      <section>
        <p className="eyebrow">Practice · separate from your live balance</p>
        <h1 className="font-display text-4xl font-bold tracking-tight">{PRACTICE_SECONDS}-second blitz</h1>
      </section>

      {phase === "intro" && (
        <section className="panel space-y-4">
          <p>
            {SLATE_SIZE} mystery stocks from real past sessions. Each chart shows the 20 sessions before a hidden date.
            Call whether the stock beat or trailed the {BENCHMARK_LABEL} from that open to the next. The ticker and date appear after each call.
          </p>
          <p className="text-sm text-mute">
            Each call uses a pretend $2,000 stake. Beat rides the stock and Trail stays with the {BENCHMARK_LABEL}.
            Nothing here touches your live $10,000.
          </p>
          <button type="button" className="btn" disabled={busy} onClick={start}>{busy ? "Loading…" : "Start practice"}</button>
        </section>
      )}

      {phase === "play" && card && round && (
        <>
          <div className="flex items-center justify-between text-sm">
            <span>Card <strong>{index + 1}</strong> of {round.cards.length} · {correct} right</span>
            <span role="timer" aria-label="Time left" className={`num text-lg font-semibold ${left <= 10 ? "text-trail" : ""}`}>{left}s</span>
          </div>
          <div className="!mt-2 h-1.5 overflow-hidden rounded bg-rule">
            <div className="h-full bg-ink transition-[width]" style={{ width: `${(left / round.seconds) * 100}%` }} />
          </div>
          <section className="panel">
            <p className="eyebrow">{card.sector}</p>
            <h2 className="font-display text-2xl font-semibold">
              {shown ? <><span className="num">{shown.ticker}</span> <span className="text-base font-normal text-mute">{formatDate(shown.session_date)}</span></> : "Mystery stock"}
            </h2>
            <Chart card={card} />
            <p className="mt-4 font-medium">{card.question}</p>
            {shown ? (
              <div className="mt-3 space-y-3" aria-live="polite">
                <div className={`rounded border p-3 text-sm ${shown.correct ? "border-beat bg-beat/5" : "border-trail bg-trail/5"}`}>
                  <p className={`font-semibold ${shown.correct ? "text-beat" : "text-trail"}`}>
                    {shown.correct ? "Right call." : "Wrong call."} You said {shown.choice === "beat" ? "Beat" : "Trail"}.
                  </p>
                  <p className="mt-1">{shown.ticker} <span className="num">{formatPct(shown.stock_return)}</span> · {BENCHMARK_LABEL} <span className="num">{formatPct(shown.sp500_return)}</span></p>
                  <p className="mt-1 text-mute">{formatSignedDollars(shown.dollar_vs_sp500)} vs {BENCHMARK_LABEL} on a {formatDollars(round.stake)} stake</p>
                </div>
                <button type="button" autoFocus className="btn w-full sm:w-auto"
                  onClick={() => (index + 1 < round.cards.length ? setIndex(index + 1) : finish(false))}>
                  {index + 1 < round.cards.length ? "Next card" : "See results"}
                </button>
              </div>
            ) : (
              <div className="mt-3 flex gap-2">
                <button type="button" disabled={busy} onClick={() => pick("beat")} className="min-h-12 flex-1 rounded bg-beat font-semibold text-white disabled:opacity-50">Beat</button>
                <button type="button" disabled={busy} onClick={() => pick("trail")} className="min-h-12 flex-1 rounded bg-trail font-semibold text-white disabled:opacity-50">Trail</button>
              </div>
            )}
          </section>
        </>
      )}

      {phase === "done" && round && (
        <section className="panel">
          <p className="eyebrow">{results.length < round.cards.length ? "Time's up" : "Round complete"}</p>
          <h2 className="font-display text-3xl font-semibold">{correct} of {results.length} right</h2>
          <p className="mt-1 text-sm text-mute">{results.length < round.cards.length && `${results.length} of ${round.cards.length} cards answered. `}{formatSignedDollars(dollars)} vs {BENCHMARK_LABEL} in practice money. Your live balance is unchanged.</p>
          <ul className="mt-4 divide-y divide-rule border-y border-rule text-sm">
            {results.map((r) => (
              <li key={r.card_id} className="flex flex-wrap justify-between gap-2 py-2">
                <span>{r.correct ? "🟩" : "🟥"} <span className="num font-semibold">{r.ticker}</span> <span className="text-mute">{formatDate(r.session_date)}</span></span>
                <span className="num">{formatPct(r.stock_return)} vs {formatPct(r.sp500_return)}</span>
              </li>
            ))}
            {results.length === 0 && <li className="py-2 text-mute">No calls made this round.</li>}
          </ul>
          <div className="mt-5 flex flex-wrap gap-2">
            <Link href="/#slate" className="btn">Play today&apos;s live slate</Link>
            <button type="button" className="btn-quiet" disabled={busy} onClick={start}>Practice again</button>
          </div>
        </section>
      )}

      {error && <p role="alert" className="text-sm text-trail">{error}</p>}
      {phase !== "done" && <Link href="/#slate" className="inline-block text-sm font-medium text-accent underline">Skip to today&apos;s live slate</Link>}
      <p className="text-xs text-mute">Past results don&apos;t predict future ones.</p>
    </div>
  );
}
