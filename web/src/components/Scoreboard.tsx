import Link from "next/link";
import { BENCHMARK_LABEL, STARTING_BALANCE } from "@/lib/constants";
import { formatDate, formatDollars, formatSignedDollars } from "@/lib/game";
import type { LeaderboardPayload } from "@/lib/service";
import { Balances } from "./Balances";
import { DemoBanner } from "./DemoBanner";
import { Rules } from "./Rules";

const tone = (n: number) => (Math.round(n) > 0 ? "text-beat" : Math.round(n) < 0 ? "text-trail" : "text-mute");

function Board({ rows, streak = false }: { rows: LeaderboardPayload["rows"]; streak?: boolean }) {
  return (
    <table className="mt-4 w-full text-sm">
      <thead className="border-b border-rule text-left text-xs text-mute">
        <tr>
          <th className="py-2 pr-2 font-medium">#</th>
          <th className="py-2 font-medium">Player</th>
          <th className="hidden py-2 text-right font-medium sm:table-cell">Days</th>
          {streak && <th className="hidden py-2 text-right font-medium sm:table-cell">Streak</th>}
          <th className="py-2 text-right font-medium">Week total</th>
          <th className="py-2 pl-2 text-right font-medium">vs {BENCHMARK_LABEL}</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-rule">
        {rows.map((r) => (
          <tr key={r.rank} className={r.is_you ? "bg-accent/5 font-semibold" : ""}>
            <td className="num py-2.5 pr-2">{r.rank}</td>
            <td className="max-w-32 truncate py-2.5 sm:max-w-none">{r.handle}{r.is_you && " (you)"}</td>
            <td className="num hidden py-2.5 text-right sm:table-cell">{r.days_played}</td>
            {streak && <td className="num hidden py-2.5 text-right sm:table-cell">{r.streak}</td>}
            <td className="num py-2.5 text-right">{formatDollars(r.week_value)}</td>
            <td className={`num py-2.5 pl-2 text-right ${tone(r.gap_vs_sp500)}`}>{formatSignedDollars(r.gap_vs_sp500)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Scoreboard({ data }: { data: LeaderboardPayload }) {
  const { balances, streak, history } = data.you;
  const last = data.previous_week;
  return (
    <>
      {data.mode === "demo" && <DemoBanner returning={history.length > 0} />}
      <div className="space-y-8">
        <section className="space-y-4">
          <div>
            <p className="eyebrow">Scoreboard</p>
            <h1 className="font-display text-4xl font-bold tracking-tight">You vs. Claude vs. {BENCHMARK_LABEL}</h1>
            <p className="mt-2 text-mute">All three balances start at {formatDollars(STARTING_BALANCE)} on your first day and compound from there.</p>
          </div>
          <Balances balances={balances} streak={streak} />
        </section>

        <section className="panel" aria-labelledby="weekly">
          <p className="eyebrow">Week of {formatDate(data.week_start)} · {data.season_week}</p>
          <h2 id="weekly" className="font-display text-2xl font-semibold">Weekly Leaderboard</h2>
          <p className="mt-1 text-sm text-mute">
            Everyone restarts at {formatDollars(STARTING_BALANCE)} each Monday. Ranked by this week&apos;s gain over the {BENCHMARK_LABEL}.
          </p>
          {data.rows.length === 0 ? (
            <div className="mt-4">
              <p className="text-sm">No results have settled this week yet.</p>
              <Link href="/#slate" className="btn mt-3">Play today&apos;s slate</Link>
            </div>
          ) : (
            <Board rows={data.rows} streak />
          )}
        </section>

        {last && (
          <section className="panel" aria-labelledby="last-week">
            <p className="eyebrow">Week of {formatDate(last.week_start)} · {last.season_week}</p>
            <h2 id="last-week" className="font-display text-2xl font-semibold">{last.final ? "Last week's final standings" : "Last week's standings"}</h2>
            {!last.final && <p className="mt-1 text-sm text-mute">Provisional. The week&apos;s last session hasn&apos;t settled yet.</p>}
            <Board rows={last.rows} />
          </section>
        )}

        <section className="panel" aria-labelledby="history">
          <h2 id="history" className="font-display text-2xl font-semibold">Your daily balances</h2>
          {history.length === 0 ? (
            <p className="mt-2 text-sm text-mute">Your history starts once your first picks settle.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-rule text-right text-xs text-mute">
                  <tr>
                    <th className="py-2 text-left font-medium">Session</th>
                    <th className="py-2 font-medium">You</th>
                    <th className="py-2 font-medium">Claude</th>
                    <th className="py-2 font-medium">{BENCHMARK_LABEL}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule text-right">
                  {[...history].reverse().slice(0, 30).map((h) => (
                    <tr key={h.session_date}>
                      <td className="py-2 pr-2 text-left">{formatDate(h.session_date)}{!h.played && <span className="text-xs text-mute"> · missed</span>}</td>
                      <td className="num py-2 pl-2">{formatDollars(h.you)}</td>
                      <td className="num py-2 pl-2">{formatDollars(h.claude)}</td>
                      <td className="num py-2 pl-2">{formatDollars(h.sp500)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <Rules />
      </div>
    </>
  );
}
