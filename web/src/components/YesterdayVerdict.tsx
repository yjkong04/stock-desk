import { BENCHMARK_LABEL } from "@/lib/constants";
import { formatSignedDollars } from "@/lib/game";
import type { PickAttribution } from "@/lib/game";
import { ShareButtons } from "./ShareButtons";

type Props = {
  verdict: {
    session_date: string;
    dollar_gap_vs_sp500: number;
    beat_claude: number;
    you_value: number;
    claude_value: number;
    sp500_value: number;
    attributions: PickAttribution[];
    share_text: string;
    share_url: string;
  };
};

export function YesterdayVerdict({ verdict }: Props) {
  return (
    <section className="animate-rise border border-rule bg-white/80 p-5 shadow-soft md:p-6">
      <p className="text-xs font-semibold uppercase tracking-[0.14em] text-mute">
        Yesterday · {verdict.session_date}
      </p>
      <h2 className="mt-2 font-display text-2xl text-ink md:text-3xl">
        {formatSignedDollars(verdict.dollar_gap_vs_sp500)} vs the {BENCHMARK_LABEL}
      </h2>
      <p className="mt-2 text-sm text-mute">
        Beat Claude on {verdict.beat_claude}/5 picks · You $
        {Math.round(verdict.you_value).toLocaleString("en-US")} · Claude $
        {Math.round(verdict.claude_value).toLocaleString("en-US")} · {BENCHMARK_LABEL} $
        {Math.round(verdict.sp500_value).toLocaleString("en-US")}
      </p>

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[28rem] text-left text-sm">
          <thead className="text-mute">
            <tr className="border-b border-rule">
              <th className="py-2 font-medium">Pick</th>
              <th className="py-2 font-medium">Call</th>
              <th className="py-2 font-medium">Size</th>
              <th className="py-2 font-medium">vs {BENCHMARK_LABEL}</th>
            </tr>
          </thead>
          <tbody>
            {verdict.attributions.map((a) => (
              <tr key={a.ticker} className="border-b border-rule/70">
                <td className="py-2 font-mono">{a.ticker}</td>
                <td className="py-2 capitalize">{a.choice}</td>
                <td className="py-2">{a.allocation_pct}%</td>
                <td className="py-2 font-mono">{formatSignedDollars(a.dollar_vs_sp500)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4">
        <ShareButtons shareText={verdict.share_text} shareUrl={verdict.share_url} />
      </div>
    </section>
  );
}
