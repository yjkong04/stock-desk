/**
 * Allocation rules and settlement math, mirroring desk/hosted_game.py.
 * In production the Python nightly job writes balances; this module computes per-pick attribution
 * for display and settles the local preview. tests/game.test.ts checks parity with Python output.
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

export type PickInput = { ticker: string; choice: Choice; allocation_pct: number };
export type Balances = { you: number; claude: number; sp500: number };
export type StreakState = { current: number; best: number; last_played_session: string | null };

export type PickAttribution = PickInput & {
  weight: number;
  stock_return: number;
  applied_return: number;
  sp500_return: number;
  excess_return: number;
  dollar_vs_sp500: number;
  pct_vs_sp500: number;
};

export function startingBalances(): Balances {
  return { you: STARTING_BALANCE, claude: STARTING_BALANCE, sp500: STARTING_BALANCE };
}

export function emptyStreak(): StreakState {
  return { current: 0, best: 0, last_played_session: null };
}

const norm = (t: string) => t.trim().toUpperCase();

export function validatePicks(picks: PickInput[], slateTickers: string[]): void {
  const slate = new Set(slateTickers.map(norm));
  const seen = new Set<string>();
  let total = 0;
  for (const p of picks) {
    const ticker = norm(p.ticker);
    if (!slate.has(ticker)) throw new AllocationError("One of those tickers is not on today's slate.");
    if (seen.has(ticker)) throw new AllocationError(`Duplicate ticker on the slate: ${ticker}.`);
    seen.add(ticker);
    const pct = p.allocation_pct;
    if (typeof pct !== "number" || !Number.isInteger(pct)) {
      throw new AllocationError(
        `Allocation for ${ticker} must be an integer percentage in ` +
          `${ALLOCATION_MIN_PCT}–${ALLOCATION_MAX_PCT}% steps of ${ALLOCATION_STEP_PCT}.`,
      );
    }
    if (pct < ALLOCATION_MIN_PCT || pct > ALLOCATION_MAX_PCT) {
      throw new AllocationError(
        `Allocation for ${ticker} must be between ${ALLOCATION_MIN_PCT}% and ${ALLOCATION_MAX_PCT}% (got ${pct}%).`,
      );
    }
    if (pct % ALLOCATION_STEP_PCT !== 0) {
      throw new AllocationError(`Allocation for ${ticker} must be in ${ALLOCATION_STEP_PCT}% steps (got ${pct}%).`);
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

/** Compensated sum, close to Python's math.fsum. */
function sum(values: number[]): number {
  let total = 0;
  let carry = 0;
  for (const v of values) {
    const next = total + v;
    carry += Math.abs(total) >= Math.abs(v) ? total - next + v : v - next + total;
    total = next;
  }
  return total + carry;
}

export function settlePortfolio(args: {
  equityBefore: number;
  picks: PickInput[];
  slateTickers: string[];
  stockReturns: Record<string, number>;
  sp500Return: number;
}) {
  validatePicks(args.picks, args.slateTickers);
  let allocated = 0;
  const attributions: PickAttribution[] = args.picks.map((p) => {
    const ticker = norm(p.ticker);
    const stock = args.stockReturns[ticker];
    if (stock === undefined || !Number.isFinite(stock)) throw new Error(`Missing return for ${ticker}.`);
    const weight = p.allocation_pct / 100;
    const applied = p.choice === "beat" ? stock : args.sp500Return;
    const excess = applied - args.sp500Return;
    allocated += p.allocation_pct;
    return {
      ticker,
      choice: p.choice,
      allocation_pct: p.allocation_pct,
      weight,
      stock_return: stock,
      applied_return: applied,
      sp500_return: args.sp500Return,
      excess_return: excess,
      dollar_vs_sp500: args.equityBefore * (weight * excess),
      pct_vs_sp500: weight * excess,
    };
  });
  const excess = sum(attributions.map((a) => a.pct_vs_sp500));
  const portfolioReturn = args.sp500Return + excess;
  return {
    equityAfter: args.equityBefore * (1 + portfolioReturn),
    portfolioReturn,
    excessReturn: excess,
    remainderPct: 100 - allocated,
    attributions,
    dollarGapVsSp500: args.equityBefore * excess,
  };
}

export function settleDay(args: {
  sessionDate: string;
  balances: Balances;
  picks: PickInput[];
  calls: Record<string, Choice>;
  stockReturns: Record<string, number>;
  sp500Return: number;
  streak: StreakState;
}): { balances: Balances; remainderPct: number; streak: StreakState; played: boolean } {
  const { balances: b, sp500Return, streak } = args;
  const index = (v: number) => v * (1 + sp500Return);
  if (!args.picks.length) {
    return {
      balances: { you: index(b.you), claude: index(b.claude), sp500: index(b.sp500) },
      remainderPct: 100,
      streak: { ...streak, current: 0 },
      played: false,
    };
  }
  const slateTickers = Object.keys(args.calls);
  const base = { slateTickers, stockReturns: args.stockReturns, sp500Return };
  const you = settlePortfolio({ ...base, equityBefore: b.you, picks: args.picks });
  const claude = settlePortfolio({
    ...base,
    equityBefore: b.claude,
    picks: defaultClaudePicks(slateTickers, args.calls),
  });
  const current = you.excessReturn > 0 ? streak.current + 1 : 0;
  return {
    balances: { you: you.equityAfter, claude: claude.equityAfter, sp500: index(b.sp500) },
    remainderPct: you.remainderPct,
    streak: { current, best: Math.max(streak.best, current), last_played_session: args.sessionDate },
    played: true,
  };
}

export function defaultClaudePicks(slateTickers: string[], calls: Record<string, Choice>): PickInput[] {
  return slateTickers.map((t) => {
    const ticker = norm(t);
    return { ticker, choice: calls[ticker] ?? "hold", allocation_pct: DEFAULT_ALLOCATION_PCT };
  });
}

/** Whether a call got the direction right. Hold and unpicked cards make no call. */
export function callIsRight(choice: Choice, stockReturn: number, sp500Return: number): boolean {
  if (choice === "beat") return stockReturn > sp500Return;
  if (choice === "trail") return stockReturn < sp500Return;
  return false;
}

/** A pick beats Claude when the player's call was right and Claude's was not. */
export function beatsClaude(you: Choice, claude: Choice, stockReturn: number, sp500Return: number): boolean {
  return callIsRight(you, stockReturn, sp500Return) && !callIsRight(claude, stockReturn, sp500Return);
}

export function isoSeasonWeek(isoDate: string): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  const day = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() + 4 - day);
  const yearStart = Date.UTC(d.getUTCFullYear(), 0, 1, 12);
  const week = Math.ceil(((d.getTime() - yearStart) / 86400000 + 1) / 7);
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

export function weekStart(isoDate: string): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() || 7) - 1));
  return d.toISOString().slice(0, 10);
}

export function previousWeekStart(isoDate: string): string {
  const d = new Date(`${weekStart(isoDate)}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 7);
  return d.toISOString().slice(0, 10);
}

export function formatDollars(n: number): string {
  return `$${Math.round(n).toLocaleString("en-US")}`;
}

export function formatSignedDollars(n: number): string {
  const r = Math.round(n);
  return `${r < 0 ? "-" : "+"}$${Math.abs(r).toLocaleString("en-US")}`;
}

export function formatPct(r: number): string {
  const v = (r * 100).toFixed(2);
  return `${Number(v) < 0 ? "" : "+"}${Number(v) === 0 ? "0.00" : v}%`;
}

export function formatDate(isoDate: string): string {
  return new Date(`${isoDate}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

export function formatLock(iso: string): string {
  return `${new Date(iso).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" })} ET`;
}
