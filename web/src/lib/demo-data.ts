/**
 * Local preview fixtures. Returns are real historical open-to-open moves (src/data/history.json).
 * The "Claude" calls here are samples from a simple momentum rule, and the UI labels them that way.
 */
import history from "@/data/history.json";
import { BENCHMARK_LABEL, Choice } from "./constants";
import { formatPct, PickInput } from "./game";
import type { SettledSlate, SlateCard } from "./store";

const COMPANIES: Record<string, [string, string, string]> = {
  AAPL: ["Apple", "Technology", "320193"],
  JPM: ["JPMorgan Chase", "Financial Services", "19617"],
  XOM: ["Exxon Mobil", "Energy", "34088"],
  UNH: ["UnitedHealth Group", "Healthcare", "731766"],
  CAT: ["Caterpillar", "Industrials", "18230"],
  AMZN: ["Amazon", "Consumer Cyclical", "1018724"],
  KO: ["Coca-Cola", "Consumer Defensive", "21344"],
  HD: ["Home Depot", "Consumer Cyclical", "354950"],
  LLY: ["Eli Lilly", "Healthcare", "59478"],
  NEE: ["NextEra Energy", "Utilities", "753308"],
  MSFT: ["Microsoft", "Technology", "789019"],
  NVDA: ["NVIDIA", "Technology", "1045810"],
  PG: ["Procter & Gamble", "Consumer Defensive", "80424"],
  BA: ["Boeing", "Industrials", "12927"],
  JNJ: ["Johnson & Johnson", "Healthcare", "200406"],
};

function sampleCard(ticker: string, prior: number, bench: number): SlateCard {
  const [name, sector, cik] = COMPANIES[ticker];
  const gap = prior - bench;
  const call: Choice = gap > 0.01 ? "beat" : gap < -0.01 ? "trail" : "hold";
  const moved = `${ticker} moved ${formatPct(prior)} over the prior five sessions, against ${formatPct(bench)} for the ${BENCHMARK_LABEL}.`;
  return {
    ticker,
    name,
    sector,
    selection_bucket: "fallback",
    selection_reason: `${formatPct(prior)} over the past five sessions`,
    claude_call: call,
    confidence: "low",
    risks: ["A five-session move is a weak guide to the next session.", "News released before the next open can reverse the trend."],
    thesis:
      call === "hold"
        ? `${moved} The gap is too small for a call.`
        : `${moved} This sample call assumes the recent trend continues for one more session.`,
    evidence: [{ url: `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}`, claim: `${name} filings on SEC EDGAR` }],
    invalidation:
      call === "hold"
        ? "No directional call, so there is nothing to invalidate."
        : `${ticker} ${call === "beat" ? "trails" : "beats"} the ${BENCHMARK_LABEL} from this open to the next.`,
  };
}

export function demoSlates(): SettledSlate[] {
  return history.slates.map((s, i) => {
    const prior = s.prior_5d as unknown as Record<string, number>;
    return {
      id: i + 1,
      number: i + 1,
      session_date: s.session_date,
      locks_at: `${s.session_date}T14:30:00.000Z`,
      cards: Object.keys(prior).map((t) => sampleCard(t, prior[t], s.prior_5d_sp500)),
      sp500_return: s.sp500_return,
      returns: s.returns as unknown as Record<string, number>,
    };
  });
}

/** The evening before the open demo slate. */
export const DEMO_NOW = "2026-12-02T02:00:00.000Z";

const p = (ticker: string, choice: Choice, allocation_pct = 20): PickInput => ({ ticker, choice, allocation_pct });

export const DEMO_RETURNING_PICKS: PickInput[][] = [
  [p("AAPL", "trail"), p("JPM", "beat", 10), p("XOM", "beat", 30), p("UNH", "beat"), p("CAT", "beat")],
  [p("AMZN", "beat", 35), p("KO", "trail", 15), p("HD", "trail", 10), p("LLY", "beat", 10), p("NEE", "beat")],
];

export const DEMO_RIVALS: { handle: string; picks: PickInput[][] }[] = [
  { handle: "atlas", picks: [[p("XOM", "beat", 40), p("CAT", "beat", 40)], [p("AMZN", "beat", 30), p("HD", "beat")]] },
  { handle: "mira", picks: [[p("AAPL", "beat", 50), p("JPM", "beat", 30)], [p("AMZN", "beat", 50), p("NEE", "beat", 30)]] },
  { handle: "noah", picks: [[p("UNH", "beat")], [p("KO", "beat", 40), p("LLY", "beat", 40)]] },
];
