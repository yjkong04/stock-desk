/**
 * Hosted settlement + allocation validation (TypeScript parity with desk/hosted_game.py).
 * User-facing strings always say "S&P 500" — never "SPY".
 */
import {
  ALLOCATION_MAX_PCT,
  ALLOCATION_MIN_PCT,
  ALLOCATION_STEP_PCT,
  BENCHMARK_LABEL,
  Choice,
  DEFAULT_ALLOCATION_PCT,
  STARTING_BALANCE,
} from "./constants";

export class AllocationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AllocationError";
  }
}

export type PickInput = {
  ticker: string;
  choice: Choice;
  allocation_pct: number;
};

export type PickAttribution = {
  ticker: string;
  choice: Choice;
  allocation_pct: number;
  weight: number;
  stock_return: number;
  applied_return: number;
  sp500_return: number;
  excess_return: number;
  dollar_vs_sp500: number;
  pct_vs_sp500: number;
};

export type Balances = {
  you: number;
  claude: number;
  sp500: number;
};

export type StreakState = {
  current: number;
  best: number;
  last_played_session: string | null;
};

export function startingBalances(): Balances {
  return {
    you: STARTING_BALANCE,
    claude: STARTING_BALANCE,
    sp500: STARTING_BALANCE,
  };
}

export function selectionWeight(allocationPct: number): number {
  return allocationPct / 100;
}

export function validatePicks(picks: PickInput[], slateTickers: string[]): void {
  const slate = slateTickers.map((t) => t.trim().toUpperCase());
  const slateSet = new Set(slate);
  const seen = new Set<string>();
  let total = 0;

  for (const p of picks) {
    const ticker = p.ticker.trim().toUpperCase();
    if (!slateSet.has(ticker)) {
      throw new AllocationError(`${ticker} is not on today's slate.`);
    }
    if (seen.has(ticker)) {
      throw new AllocationError(`Duplicate ticker on the slate: ${ticker}.`);
    }
    seen.add(ticker);

    const pct = p.allocation_pct;
    if (!Number.isInteger(pct) || !Number.isFinite(pct)) {
      throw new AllocationError(
        `Allocation for ${ticker} must be an integer percentage in ` +
          `${ALLOCATION_MIN_PCT}–${ALLOCATION_MAX_PCT}% steps of ${ALLOCATION_STEP_PCT}.`,
      );
    }
    if (pct < ALLOCATION_MIN_PCT || pct > ALLOCATION_MAX_PCT) {
      throw new AllocationError(
        `Allocation for ${ticker} must be between ${ALLOCATION_MIN_PCT}% and ` +
          `${ALLOCATION_MAX_PCT}% (got ${pct}%).`,
      );
    }
    if (pct % ALLOCATION_STEP_PCT !== 0) {
      throw new AllocationError(
        `Allocation for ${ticker} must be in ${ALLOCATION_STEP_PCT}% steps (got ${pct}%).`,
      );
    }
    if (p.choice !== "beat" && p.choice !== "trail" && p.choice !== "hold") {
      throw new AllocationError(`Choice for ${ticker} must be beat, trail, or hold.`);
    }
    total += pct;
  }

  if (total > 100) {
    throw new AllocationError(
      `Total allocation is ${total}%, which exceeds 100%. ` +
        `Unallocated remainder tracks the ${BENCHMARK_LABEL}; there is no shorting or leverage.`,
    );
  }
}

function appliedReturn(choice: Choice, stockR: number, benchR: number): number {
  return choice === "beat" ? stockR : benchR;
}

function portfolioReturn(
  picks: PickInput[],
  stockReturns: Record<string, number>,
  benchR: number,
): { portfolioReturn: number; remainderPct: number; attributions: PickAttribution[] } {
  let allocated = 0;
  const attributions: PickAttribution[] = [];
  for (const p of picks) {
    const ticker = p.ticker.trim().toUpperCase();
    const w = selectionWeight(p.allocation_pct);
    const stockR = stockReturns[ticker] ?? 0;
    const applied = appliedReturn(p.choice, stockR, benchR);
    const excess = applied - benchR;
    attributions.push({
      ticker,
      choice: p.choice,
      allocation_pct: p.allocation_pct,
      weight: w,
      stock_return: stockR,
      applied_return: applied,
      sp500_return: benchR,
      excess_return: excess,
      dollar_vs_sp500: 0,
      pct_vs_sp500: w * excess,
    });
    allocated += p.allocation_pct;
  }
  const excessSum = attributions.reduce((s, a) => s + a.pct_vs_sp500, 0);
  return {
    portfolioReturn: benchR + excessSum,
    remainderPct: 100 - allocated,
    attributions,
  };
}

function withDollarAttribution(
  attributions: PickAttribution[],
  equityBefore: number,
): PickAttribution[] {
  return attributions.map((a) => ({
    ...a,
    dollar_vs_sp500: equityBefore * a.pct_vs_sp500,
  }));
}

export function settlePortfolio(args: {
  equityBefore: number;
  picks: PickInput[];
  slateTickers: string[];
  stockReturns: Record<string, number>;
  sp500Return: number;
}): {
  equityAfter: number;
  portfolioReturn: number;
  remainderPct: number;
  attributions: PickAttribution[];
  dollarGapVsSp500: number;
} {
  validatePicks(args.picks, args.slateTickers);
  const { portfolioReturn: youR, remainderPct, attributions } = portfolioReturn(
    args.picks,
    args.stockReturns,
    args.sp500Return,
  );
  const equityAfter = args.equityBefore * (1 + youR);
  const benchAfter = args.equityBefore * (1 + args.sp500Return);
  return {
    equityAfter,
    portfolioReturn: youR,
    remainderPct,
    attributions: withDollarAttribution(attributions, args.equityBefore),
    dollarGapVsSp500: equityAfter - benchAfter,
  };
}

export function defaultClaudePicks(
  slateTickers: string[],
  calls: Record<string, Choice>,
): PickInput[] {
  return slateTickers.map((t) => {
    const ticker = t.trim().toUpperCase();
    return {
      ticker,
      choice: calls[ticker] ?? "hold",
      allocation_pct: DEFAULT_ALLOCATION_PCT,
    };
  });
}

export function beatClaudeCount(
  youAttrs: PickAttribution[],
  claudeAttrs: PickAttribution[],
): number {
  const byTicker = new Map(claudeAttrs.map((a) => [a.ticker, a]));
  let n = 0;
  for (const y of youAttrs) {
    const c = byTicker.get(y.ticker);
    if (!c) continue;
    // A pick "beats Claude" when your dollar attribution exceeds Claude's on that card.
    if (y.dollar_vs_sp500 > c.dollar_vs_sp500) n += 1;
  }
  return n;
}

export function isoSeasonWeek(isoDate: string): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  // ISO week: Thursday-based year, week starts Monday.
  const day = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() + 4 - day);
  const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
  const week = Math.ceil(((d.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

export function formatDollars(n: number): string {
  const sign = n < 0 ? "-" : "";
  const abs = Math.abs(n);
  return `${sign}$${abs.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })}`;
}

export function formatSignedDollars(n: number): string {
  const sign = n > 0 ? "+" : n < 0 ? "-" : "";
  const abs = Math.abs(n);
  return `${sign}$${abs.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })}`;
}
