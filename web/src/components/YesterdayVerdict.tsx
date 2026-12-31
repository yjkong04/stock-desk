import { BENCHMARK_LABEL, Choice } from "@/lib/constants";
import { formatDate, formatPct, formatSignedDollars } from "@/lib/game";
import type { TodayPayload } from "@/lib/service";
import { ShareButtons } from "./ShareButtons";

const tone = (n: number) => (Math.round(n) > 0 ? "text-beat" : Math.round(n) < 0 ? "text-trail" : "text-mute");
const label = (c: Choice) => (c === "hold" ? "Skipped" : c === "beat" ? "Beat" : "Trail");

export function YesterdayVerdict({ v }: { v: NonNullable<TodayPayload["yesterday"]> }) {
  return (
    <section className="panel" aria-labelledby="verdict">
      <p className="eyebrow">Your settled result · Day {v.day_number} · {formatDate(v.session_date)}</p>
      <h2 id="verdict" className="mt-1 font-display text-3xl font-semibold">
        <span className={tone(v.dollar_gap_vs_sp500)}>{formatSignedDollars(v.dollar_gap_vs_sp500)}</span> vs {BENCHMARK_LABEL}
      </h2>
      <p className="mt-1 text-sm text-mute">
        You beat Claude on <strong className="text-ink">{v.beat_claude} of 5</strong> picks. Claude finished{" "}
        {formatSignedDollars(v.claude_gap_vs_sp500)} vs the {BENCHMARK_LABEL}, which moved {formatPct(v.sp500_return)}.
      </p>
      <ul className="mt-4 divide-y divide-rule border-y border-rule text-sm">
        {v.attributions.map((a) => (
          <li key={a.ticker} className="flex items-center justify-between gap-3 py-2.5">
            <div className="min-w-0">
              <p>
                <span className="num font-semibold">{a.ticker}</span> · {label(a.choice)}
                {a.choice !== "hold" && ` · ${a.allocation_pct}%`}
                {a.beat_claude && <span className="ml-2 rounded bg-beat/10 px-1.5 py-0.5 text-xs font-semibold text-beat">Beat Claude</span>}
              </p>
              <p className="text-xs text-mute">
                Stock {formatPct(a.stock_return)} · Claude: <span className="capitalize">{a.claude_call}</span>
              </p>
            </div>
            <span className={`num shrink-0 font-semibold ${tone(a.dollar_vs_sp500)}`}>{formatSignedDollars(a.dollar_vs_sp500)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-mute">
        Each amount is what that pick and stake added or lost against holding the {BENCHMARK_LABEL}.
        {v.remainder_pct > 0 && ` ${v.remainder_pct}% unallocated tracked the index.`}
      </p>
      <ShareButtons text={v.share_text} url={v.share_url} day={v.day_number} />
    </section>
  );
}

export function Recap({ r }: { r: NonNullable<TodayPayload["recap"]> }) {
  return (
    <section className="panel" aria-labelledby="recap">
      <p className="eyebrow">Last settled result · Day {r.day_number} · {formatDate(r.session_date)}</p>
      <h2 id="recap" className="mt-1 font-display text-2xl font-semibold">
        Claude finished <span className={tone(r.claude_gap_vs_sp500)}>{formatSignedDollars(r.claude_gap_vs_sp500)}</span> vs {BENCHMARK_LABEL}
      </h2>
      <p className="mt-1 text-sm text-mute">On a $10,000 balance. The {BENCHMARK_LABEL} moved {formatPct(r.sp500_return)}.</p>
      <ul className="mt-3 divide-y divide-rule border-t border-rule text-sm">
        {r.cards.map((c) => (
          <li key={c.ticker} className="flex items-center justify-between gap-3 py-2">
            <span className="min-w-0 truncate"><span className="num font-semibold">{c.ticker}</span> <span className="text-mute">{c.name}</span></span>
            <span className="shrink-0 text-right">
              <span className="mr-3 text-xs capitalize text-mute">Claude: {c.claude_call}</span>
              <span className="num">{formatPct(c.stock_return)}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
