"use client";

import { useEffect, useState } from "react";
import { BENCHMARK_LABEL, STARTING_BALANCE } from "@/lib/constants";

type Row = {
  rank: number;
  handle: string;
  you_value: number;
  claude_value: number;
  sp500_value: number;
  streak_current: number;
  streak_best: number;
};

type Board = {
  season_week: string;
  rows: Row[];
};

export function ScoreboardClient() {
  const [board, setBoard] = useState<Board | null>(null);

  useEffect(() => {
    void (async () => {
      const res = await fetch("/api/leaderboard");
      setBoard(await res.json());
    })();
  }, []);

  return (
    <div className="space-y-6">
      <section className="animate-rise">
        <div className="h-1 w-24 bg-accent animate-rule" />
        <h1 className="mt-4 font-display text-4xl text-ink">You · Claude · S&P 500</h1>
        <p className="mt-2 max-w-2xl text-mute">
          All three compound from ${STARTING_BALANCE.toLocaleString("en-US")}. Weekly leaderboard
          resets each ISO week (Monday) so latecomers can still win the week.
        </p>
      </section>

      <section className="border border-rule bg-white/80 p-5 shadow-soft">
        <h2 className="font-display text-2xl">
          Weekly leaderboard{board ? ` · ${board.season_week}` : ""}
        </h2>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead className="text-mute">
              <tr className="border-b border-rule">
                <th className="py-2 font-medium">#</th>
                <th className="py-2 font-medium">Handle</th>
                <th className="py-2 font-medium">You</th>
                <th className="py-2 font-medium">Claude</th>
                <th className="py-2 font-medium">{BENCHMARK_LABEL}</th>
                <th className="py-2 font-medium">Streak</th>
              </tr>
            </thead>
            <tbody>
              {(board?.rows ?? []).map((r) => (
                <tr key={r.handle + r.rank} className="border-b border-rule/70">
                  <td className="py-2">{r.rank}</td>
                  <td className="py-2 font-medium">@{r.handle}</td>
                  <td className="py-2 font-mono">${Math.round(r.you_value).toLocaleString("en-US")}</td>
                  <td className="py-2 font-mono">
                    ${Math.round(r.claude_value).toLocaleString("en-US")}
                  </td>
                  <td className="py-2 font-mono">
                    ${Math.round(r.sp500_value).toLocaleString("en-US")}
                  </td>
                  <td className="py-2">
                    {r.streak_current} / best {r.streak_best}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
