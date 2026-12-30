/**
 * Seeded local preview fixtures when DATABASE_URL is unset.
 * Realistic historical shape so `npm run build` and live UI verification work offline.
 */
import {
  BENCHMARK_LABEL,
  Choice,
  Confidence,
  DEFAULT_ALLOCATION_PCT,
  STARTING_BALANCE,
} from "./constants";

export type Evidence = { url: string; claim: string };

export type SlateCardRow = {
  ticker: string;
  name: string;
  issuer_id: string;
  sector: string;
  selection_bucket: string;
  selection_reason: string;
  claude_call: Choice;
  thesis: string;
  evidence: Evidence[];
  invalidation: string;
  confidence: Confidence;
};

export type SlateRow = {
  id: number;
  session_date: string;
  published_at: string;
  locks_at: string;
  selection_seed: number;
  cards: SlateCardRow[];
};

export type SettlementRow = {
  slate_id: number;
  ticker: string;
  stock_return: number;
  sp500_return: number;
};

export type PlayerRow = {
  id: string;
  handle: string | null;
  email: string | null;
  created_at: string;
  claimed_at: string | null;
};

export type PickRow = {
  player_id: string;
  slate_id: number;
  ticker: string;
  choice: Choice;
  allocation_pct: number;
  entry_amount: number;
  locked_at: string;
};

export type EquityRow = {
  player_id: string;
  session_date: string;
  season_week: string;
  you_value: number;
  claude_value: number;
  sp500_value: number;
  benchmark_remainder_pct: number;
  played: boolean;
};

export type StreakRow = {
  player_id: string;
  current: number;
  best: number;
  last_played_session: string | null;
};

export type EventRow = {
  id: number;
  player_id: string | null;
  event_name: string;
  payload_json: Record<string, unknown>;
  created_at: string;
};

/** Fixed demo dates: yesterday settled, today still open (locks far in the future for local play). */
export const DEMO_YESTERDAY = "2025-12-22";
export const DEMO_TODAY = "2025-12-23";
export const DEMO_WEEK = "2025-W52";

const SRC = "https://www.sec.gov/Archives/edgar/data/0000320193/000032019325000001/aapl-demo.htm";

function card(
  partial: Omit<SlateCardRow, "evidence" | "confidence" | "invalidation"> & {
    evidence?: Evidence[];
    confidence?: Confidence;
    invalidation?: string;
  },
): SlateCardRow {
  return {
    evidence: partial.evidence ?? [
      { url: SRC, claim: `${partial.ticker} catalyst noted in recent public filing.` },
    ],
    confidence: partial.confidence ?? "medium",
    invalidation:
      partial.invalidation ??
      `A gap move against the call before the next open would invalidate ${partial.ticker}.`,
    ...partial,
  };
}

export function seedDemoSlates(): { yesterday: SlateRow; today: SlateRow } {
  const yesterday: SlateRow = {
    id: 1,
    session_date: DEMO_YESTERDAY,
    published_at: `${DEMO_YESTERDAY}T21:30:00.000Z`,
    locks_at: `${DEMO_YESTERDAY}T14:30:00.000Z`,
    selection_seed: 1001,
    cards: [
      card({
        ticker: "AAPL",
        name: "Apple Inc.",
        issuer_id: "320193",
        sector: "Technology",
        selection_bucket: "anchor",
        selection_reason: "Large-cap anchor: Apple Inc.",
        claude_call: "beat",
        thesis: `Services mix and installed base support a next-session edge vs the ${BENCHMARK_LABEL}.`,
      }),
      card({
        ticker: "JPM",
        name: "JPMorgan Chase",
        issuer_id: "19617",
        sector: "Financials",
        selection_bucket: "screener",
        selection_reason: "Screener signal for JPMorgan Chase",
        claude_call: "trail",
        thesis: `Rate-sensitivity skews risk toward trailing the ${BENCHMARK_LABEL} into the next open.`,
      }),
      card({
        ticker: "XOM",
        name: "Exxon Mobil",
        issuer_id: "34088",
        sector: "Energy",
        selection_bucket: "catalyst",
        selection_reason: "Recent catalyst for Exxon Mobil",
        claude_call: "hold",
        thesis: `Evidence is balanced; default is tracking the ${BENCHMARK_LABEL}.`,
      }),
      card({
        ticker: "UNH",
        name: "UnitedHealth Group",
        issuer_id: "731766",
        sector: "Health Care",
        selection_bucket: "screener",
        selection_reason: "Screener signal for UnitedHealth Group",
        claude_call: "beat",
        thesis: `Managed-care momentum supports beating the ${BENCHMARK_LABEL} by the next open.`,
      }),
      card({
        ticker: "CAT",
        name: "Caterpillar",
        issuer_id: "18230",
        sector: "Industrials",
        selection_bucket: "catalyst",
        selection_reason: "Recent catalyst for Caterpillar",
        claude_call: "trail",
        thesis: `Order commentary looks soft vs the ${BENCHMARK_LABEL} overnight.`,
      }),
    ],
  };

  const today: SlateRow = {
    id: 2,
    session_date: DEMO_TODAY,
    published_at: `${DEMO_TODAY}T21:30:00.000Z`,
    // Far-future lock so local preview can still submit picks.
    locks_at: "2099-01-01T14:30:00.000Z",
    selection_seed: 1002,
    cards: [
      card({
        ticker: "MSFT",
        name: "Microsoft",
        issuer_id: "789019",
        sector: "Technology",
        selection_bucket: "anchor",
        selection_reason: "Large-cap anchor: Microsoft",
        claude_call: "beat",
        thesis: `Cloud backlog commentary supports a next-open edge vs the ${BENCHMARK_LABEL}.`,
      }),
      card({
        ticker: "NVDA",
        name: "NVIDIA",
        issuer_id: "1045810",
        sector: "Technology",
        selection_bucket: "catalyst",
        selection_reason: "Recent catalyst for NVIDIA",
        claude_call: "beat",
        thesis: `Accelerator demand still looks firm relative to the ${BENCHMARK_LABEL}.`,
      }),
      card({
        ticker: "PG",
        name: "Procter & Gamble",
        issuer_id: "80424",
        sector: "Consumer Staples",
        selection_bucket: "screener",
        selection_reason: "Screener signal for Procter & Gamble",
        claude_call: "hold",
        thesis: `Defensive staples look roughly in line with the ${BENCHMARK_LABEL}.`,
      }),
      card({
        ticker: "BA",
        name: "Boeing",
        issuer_id: "12927",
        sector: "Industrials",
        selection_bucket: "catalyst",
        selection_reason: "Recent catalyst for Boeing",
        claude_call: "trail",
        thesis: `Delivery risk tilts toward trailing the ${BENCHMARK_LABEL} by the next open.`,
      }),
      card({
        ticker: "JNJ",
        name: "Johnson & Johnson",
        issuer_id: "200406",
        sector: "Health Care",
        selection_bucket: "screener",
        selection_reason: "Screener signal for Johnson & Johnson",
        claude_call: "hold",
        thesis: `Pipeline news is mixed; stay with the ${BENCHMARK_LABEL} until clearer.`,
      }),
    ],
  };

  return { yesterday, today };
}

/** Open→next-open demo returns for yesterday's slate (stock vs S&P 500). */
export function seedDemoSettlements(): SettlementRow[] {
  const sp500 = 0.004; // +0.4%
  return [
    { slate_id: 1, ticker: "AAPL", stock_return: 0.018, sp500_return: sp500 },
    { slate_id: 1, ticker: "JPM", stock_return: -0.006, sp500_return: sp500 },
    { slate_id: 1, ticker: "XOM", stock_return: 0.002, sp500_return: sp500 },
    { slate_id: 1, ticker: "UNH", stock_return: 0.012, sp500_return: sp500 },
    { slate_id: 1, ticker: "CAT", stock_return: -0.01, sp500_return: sp500 },
  ];
}

export function seedLeaderboardPlayers(): {
  players: PlayerRow[];
  equity: EquityRow[];
  streaks: StreakRow[];
} {
  const players: PlayerRow[] = [
    {
      id: "11111111-1111-1111-1111-111111111111",
      handle: "atlas",
      email: null,
      created_at: "2025-12-01T12:00:00.000Z",
      claimed_at: "2025-12-01T12:05:00.000Z",
    },
    {
      id: "22222222-2222-2222-2222-222222222222",
      handle: "mira",
      email: null,
      created_at: "2025-12-10T12:00:00.000Z",
      claimed_at: "2025-12-10T12:05:00.000Z",
    },
    {
      id: "33333333-3333-3333-3333-333333333333",
      handle: "noah",
      email: null,
      created_at: "2025-12-15T12:00:00.000Z",
      claimed_at: "2025-12-15T12:05:00.000Z",
    },
  ];
  const equity: EquityRow[] = [
    {
      player_id: players[0].id,
      session_date: DEMO_YESTERDAY,
      season_week: DEMO_WEEK,
      you_value: 10_420,
      claude_value: 10_180,
      sp500_value: 10_040,
      benchmark_remainder_pct: 0,
      played: true,
    },
    {
      player_id: players[1].id,
      session_date: DEMO_YESTERDAY,
      season_week: DEMO_WEEK,
      you_value: 10_210,
      claude_value: 10_180,
      sp500_value: 10_040,
      benchmark_remainder_pct: 20,
      played: true,
    },
    {
      player_id: players[2].id,
      session_date: DEMO_YESTERDAY,
      season_week: DEMO_WEEK,
      you_value: 9_980,
      claude_value: 10_180,
      sp500_value: 10_040,
      benchmark_remainder_pct: 40,
      played: true,
    },
  ];
  const streaks: StreakRow[] = [
    { player_id: players[0].id, current: 3, best: 5, last_played_session: DEMO_YESTERDAY },
    { player_id: players[1].id, current: 1, best: 2, last_played_session: DEMO_YESTERDAY },
    { player_id: players[2].id, current: 0, best: 1, last_played_session: DEMO_YESTERDAY },
  ];
  return { players, equity, streaks };
}

export type PracticeCard = {
  id: string;
  /** Hidden until after the pick. */
  ticker: string;
  session_date: string;
  sector: string;
  selection_reason: string;
  /** Shown chart-free: one-line setup without naming the ticker. */
  prompt: string;
  stock_return: number;
  sp500_return: number;
};

export function seedPracticeDeck(): PracticeCard[] {
  return [
    {
      id: "p1",
      ticker: "COST",
      session_date: "2024-06-14",
      sector: "Consumer Staples",
      selection_reason: "Membership fee catalyst week",
      prompt: "Will this staples name beat the S&P 500 by the next open?",
      stock_return: 0.011,
      sp500_return: 0.003,
    },
    {
      id: "p2",
      ticker: "AMD",
      session_date: "2024-09-05",
      sector: "Technology",
      selection_reason: "Chip guidance week",
      prompt: "Will this semiconductor beat the S&P 500 by the next open?",
      stock_return: -0.014,
      sp500_return: 0.002,
    },
    {
      id: "p3",
      ticker: "KO",
      session_date: "2025-01-17",
      sector: "Consumer Staples",
      selection_reason: "Defensive screener hit",
      prompt: "Will this beverage name beat the S&P 500 by the next open?",
      stock_return: 0.004,
      sp500_return: 0.005,
    },
    {
      id: "p4",
      ticker: "GS",
      session_date: "2025-03-11",
      sector: "Financials",
      selection_reason: "Trading-desk catalyst",
      prompt: "Will this bank beat the S&P 500 by the next open?",
      stock_return: 0.016,
      sp500_return: 0.001,
    },
    {
      id: "p5",
      ticker: "NEE",
      session_date: "2025-05-02",
      sector: "Utilities",
      selection_reason: "Rate-sensitive utility screen",
      prompt: "Will this utility beat the S&P 500 by the next open?",
      stock_return: -0.008,
      sp500_return: 0.004,
    },
  ];
}

export { DEFAULT_ALLOCATION_PCT, STARTING_BALANCE };
