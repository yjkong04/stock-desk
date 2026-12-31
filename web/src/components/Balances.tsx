import { BENCHMARK_LABEL, STARTING_BALANCE } from "@/lib/constants";
import { Balances as B, formatDollars, formatPct, StreakState } from "@/lib/game";

export function Balances({ balances, streak }: { balances: B; streak: StreakState }) {
  const items: [string, number][] = [["You", balances.you], ["Claude", balances.claude], [BENCHMARK_LABEL, balances.sp500]];
  return (
    <section aria-label="Balances">
      <dl className="grid grid-cols-3 divide-x divide-rule rounded-md border border-rule bg-white">
        {items.map(([label, v]) => (
          <div key={label} className="px-2 py-3 text-center sm:px-4">
            <dt className="eyebrow">{label}</dt>
            <dd className="num mt-1 text-base font-semibold sm:text-xl">{formatDollars(v)}</dd>
            <dd className={`num text-xs ${v < STARTING_BALANCE ? "text-trail" : v > STARTING_BALANCE ? "text-beat" : "text-mute"}`}>
              {formatPct(v / STARTING_BALANCE - 1)}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-sm text-mute">
        Streak: <strong className="text-ink">{streak.current}</strong> current · <strong className="text-ink">{streak.best}</strong> best
      </p>
    </section>
  );
}
