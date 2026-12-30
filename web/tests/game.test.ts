import { describe, expect, it } from "vitest";
import { Choice, DEFAULT_ALLOCATION_PCT, STARTING_BALANCE } from "@/lib/constants";
import { AllocationError, beatsClaude, emptyStreak, formatPct, formatSignedDollars, isoSeasonWeek, PickInput, settleDay, settlePortfolio, validatePicks, weekStart } from "@/lib/game";
import fixture from "./fixtures/parity.json";

const T = ["A", "B", "C", "D", "E"];
const p = (ticker: string, allocation_pct: number, choice: Choice = "beat"): PickInput => ({ ticker, choice, allocation_pct });

describe("validatePicks", () => {
  it("accepts the default and the limits", () => {
    expect(() => validatePicks(T.map((t) => p(t, DEFAULT_ALLOCATION_PCT)), T)).not.toThrow();
    expect(() => validatePicks([p("A", 50), p("B", 50), p("C", 0)], T)).not.toThrow();
  });
  it.each([-5, 55, 100, 7, 12.5, NaN, "20" as unknown as number])("rejects %s", (pct) => {
    expect(() => validatePicks([p("A", pct)], T)).toThrow(AllocationError);
  });
  it("rejects totals over 100, duplicates, unknown tickers and bad choices", () => {
    expect(() => validatePicks([p("A", 50), p("B", 50), p("C", 5)], T)).toThrow(/105%/);
    expect(() => validatePicks([p("A", 10), p("a", 10)], T)).toThrow(/Duplicate/);
    expect(() => validatePicks([p("ZZZ", 10)], T)).toThrow(/not on today's slate/);
    expect(() => validatePicks([p("A", 10, "short" as Choice)], T)).toThrow(/Choice/);
  });
});

describe("settlement parity with desk/hosted_game.py", () => {
  it.each(fixture.cases.map((c, i) => [i, c] as const))("case %i", (_, c) => {
    const args = { picks: c.picks as PickInput[], stockReturns: c.returns as Record<string, number>, sp500Return: c.sp500_return };
    const calls = c.calls as Record<string, Choice>;
    const got = settleDay({ ...args, sessionDate: c.session_date, balances: c.balances, calls, streak: c.streak });
    for (const k of ["you", "claude", "sp500"] as const) expect(got.balances[k]).toBeCloseTo(c.expected.balances[k], 8);
    expect(got.remainderPct).toBe(c.expected.remainder_pct);
    expect(got.streak).toEqual(c.expected.streak);
    const one = settlePortfolio({ ...args, equityBefore: c.balances.you, slateTickers: Object.keys(calls) });
    one.attributions.forEach((a, i) => expect(a.dollar_vs_sp500).toBeCloseTo(c.expected.dollars[i], 8));
    expect(isoSeasonWeek(c.session_date)).toBe(c.season_week);
  });
  it.each(Object.entries(fixture.weeks))("ISO week of %s", (d, w) => expect(isoSeasonWeek(d)).toBe(w));
});

describe("settlement rules", () => {
  const balances = { you: 10_000, claude: 11_000, sp500: 12_000 };
  const streak = { current: 2, best: 3, last_played_session: "2026-11-30" };
  it("starts at $10,000 with a $2,000 default stake", () => {
    expect((STARTING_BALANCE * DEFAULT_ALLOCATION_PCT) / 100).toBe(2000);
  });
  it("a missed day tracks the index and resets the streak", () => {
    const r = settleDay({ sessionDate: "2026-12-01", balances, picks: [], calls: { A: "beat" }, stockReturns: { A: 0.5 }, sp500Return: 0.01, streak });
    expect(r.balances.you).toBeCloseTo(10_100);
    expect(r.balances.claude).toBeCloseTo(11_110);
    expect(r).toMatchObject({ played: false, remainderPct: 100, streak: { ...streak, current: 0 } });
  });
  it("an index-only day is exactly a tie", () => {
    const r = settleDay({ sessionDate: "2026-12-01", balances, picks: [p("A", 35, "trail"), p("B", 15, "trail")], calls: { A: "trail", B: "hold" }, stockReturns: { A: 0.3, B: -0.2 }, sp500Return: 0.0123456, streak: emptyStreak() });
    expect(r.balances.you).toBe(10_000 * 1.0123456);
    expect(r.streak.current).toBe(0);
  });
  it("refuses a missing return", () => {
    expect(() => settlePortfolio({ equityBefore: 1, picks: [p("A", 20)], slateTickers: T, stockReturns: {}, sp500Return: 0 })).toThrow(/Missing/);
  });
  it("counts beating Claude only when you were right and Claude was not", () => {
    expect(beatsClaude("beat", "trail", 0.02, 0.01)).toBe(true);
    expect(beatsClaude("trail", "hold", 0, 0.01)).toBe(true);
    expect(beatsClaude("beat", "beat", 0.02, 0.01)).toBe(false);
    expect(beatsClaude("hold", "trail", 0.02, 0.01)).toBe(false);
  });
  it("formats", () => {
    expect(weekStart("2027-01-03")).toBe("2026-12-28");
    expect(formatSignedDollars(-1234.4)).toBe("-$1,234");
    expect(formatSignedDollars(-0.2)).toBe("+$0");
    expect(formatPct(-0.00001)).toBe("+0.00%");
  });
});
