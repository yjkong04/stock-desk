"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PRACTICE_SECONDS } from "@/lib/constants";

type Card = {
  id: string;
  sector: string;
  selection_reason: string;
  prompt: string;
};

type Result = {
  ticker: string;
  session_date: string;
  stock_return: number;
  sp500_return: number;
  won: boolean;
  dollar_vs_sp500_on_20pct: number;
};

export function PracticeClient() {
  const [cards, setCards] = useState<Card[]>([]);
  const [idx, setIdx] = useState(0);
  const [seconds, setSeconds] = useState(PRACTICE_SECONDS);
  const [running, setRunning] = useState(false);
  const [last, setLast] = useState<Result | null>(null);
  const [score, setScore] = useState(0);
  const [done, setDone] = useState(false);

  useEffect(() => {
    void (async () => {
      const res = await fetch("/api/practice");
      const data = await res.json();
      setCards(data.cards ?? []);
      setRunning(true);
    })();
  }, []);

  useEffect(() => {
    if (!running || done) return;
    if (seconds <= 0) {
      setDone(true);
      void fetch("/api/practice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ completed: true }),
      });
      return;
    }
    const t = setTimeout(() => setSeconds((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [seconds, running, done]);

  async function pick(choice: "beat" | "trail") {
    const card = cards[idx];
    if (!card || done) return;
    const res = await fetch("/api/practice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ card_id: card.id, choice }),
    });
    const data = await res.json();
    if (!res.ok) return;
    const result = data.result as Result;
    setLast(result);
    if (result.won) setScore((s) => s + 1);
    if (idx + 1 >= cards.length) {
      setDone(true);
      void fetch("/api/practice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ completed: true }),
      });
    } else {
      setIdx((i) => i + 1);
    }
  }

  const card = cards[idx];

  return (
    <div className="space-y-6">
      <section className="animate-rise">
        <div className="h-1 w-24 bg-accent animate-rule" />
        <h1 className="mt-4 font-display text-4xl text-ink">60-second practice blitz</h1>
        <p className="mt-2 max-w-2xl text-mute">
          Five historical 1-session cards. Tickers and dates stay hidden until you pick. Instant
          Beat/Trail settlement vs the S&P 500 — completely separate from your live $10,000
          balance.
        </p>
      </section>

      <div className="flex flex-wrap items-center gap-4 font-mono text-sm">
        <span className={seconds <= 10 ? "animate-tick text-trail" : ""}>
          {seconds}s
        </span>
        <span>
          Card {Math.min(idx + 1, cards.length || 5)}/{cards.length || 5}
        </span>
        <span>Score {score}</span>
      </div>

      {!done && card ? (
        <article className="animate-rise border border-rule bg-white/80 p-6 shadow-soft">
          <p className="text-sm text-mute">
            {card.sector} · {card.selection_reason}
          </p>
          <h2 className="mt-3 font-display text-2xl">{card.prompt}</h2>
          <div className="mt-5 flex gap-2">
            <button
              type="button"
              onClick={() => void pick("beat")}
              className="rounded bg-beat px-5 py-2.5 text-sm font-semibold text-white"
            >
              Beat
            </button>
            <button
              type="button"
              onClick={() => void pick("trail")}
              className="rounded bg-trail px-5 py-2.5 text-sm font-semibold text-white"
            >
              Trail
            </button>
          </div>
        </article>
      ) : null}

      {last ? (
        <p className="text-sm">
          Revealed <span className="font-mono">{last.ticker}</span> on {last.session_date}: stock{" "}
          {(last.stock_return * 100).toFixed(1)}% vs S&P 500 {(last.sp500_return * 100).toFixed(1)}%
          · {last.won ? "You won the card" : "S&P 500 won the card"}
        </p>
      ) : null}

      {done ? (
        <section className="border border-rule bg-white/80 p-6">
          <h2 className="font-display text-2xl">Blitz complete · {score}/5</h2>
          <p className="mt-2 text-mute">Ready for today’s live slate?</p>
          <Link
            href="/"
            className="mt-4 inline-block rounded bg-ink px-5 py-2.5 text-sm font-semibold text-white hover:bg-accent"
          >
            Play today’s live slate
          </Link>
        </section>
      ) : null}
    </div>
  );
}
