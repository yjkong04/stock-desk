import { describe, expect, it } from "vitest";
import {
  AllocationError,
  defaultClaudePicks,
  settlePortfolio,
  startingBalances,
  validatePicks,
} from "@/lib/game";
import { BENCHMARK_LABEL, STARTING_BALANCE } from "@/lib/constants";

const SLATE = ["AAPL", "JPM", "XOM", "UNH", "CAT"];

describe("validatePicks", () => {
  it("accepts default 20% across five names", () => {
    expect(() =>
      validatePicks(
        SLATE.map((t) => ({ ticker: t, choice: "beat" as const, allocation_pct: 20 })),
        SLATE,
      ),
    ).not.toThrow();
  });

  it("rejects total over 100%", () => {
    expect(() =>
      validatePicks(
        [
          { ticker: "AAPL", choice: "beat", allocation_pct: 50 },
          { ticker: "JPM", choice: "beat", allocation_pct: 50 },
          { ticker: "XOM", choice: "beat", allocation_pct: 20 },
          { ticker: "UNH", choice: "beat", allocation_pct: 0 },
          { ticker: "CAT", choice: "beat", allocation_pct: 0 },
        ],
        SLATE,
      ),
    ).toThrow(AllocationError);
  });

  it("rejects allocation above 50%", () => {
    expect(() =>
      validatePicks([{ ticker: "AAPL", choice: "beat", allocation_pct: 55 }], SLATE),
    ).toThrow(/between 0% and 50%/);
  });

  it("rejects non-5% steps", () => {
    expect(() =>
      validatePicks([{ ticker: "AAPL", choice: "beat", allocation_pct: 22 }], SLATE),
    ).toThrow(/5% steps/);
  });

  it("rejects negative allocation", () => {
    expect(() =>
      validatePicks([{ ticker: "AAPL", choice: "beat", allocation_pct: -5 }], SLATE),
    ).toThrow();
  });

  it("rejects unknown tickers", () => {
    expect(() =>
      validatePicks([{ ticker: "ZZZ", choice: "beat", allocation_pct: 20 }], SLATE),
    ).toThrow(/not on today's slate/);
  });

  it("mentions S&P 500 never SPY in over-allocation message", () => {
    try {
      validatePicks(
        SLATE.map((t) => ({ ticker: t, choice: "beat" as const, allocation_pct: 30 })),
        SLATE,
      );
    } catch (e) {
      const msg = String(e);
      expect(msg).toContain(BENCHMARK_LABEL);
      expect(msg).not.toContain("SPY");
    }
  });
});

describe("settlePortfolio parity with Option A", () => {
  it("default 20% beat on +10% stock vs flat index adds $200", () => {
    const result = settlePortfolio({
      equityBefore: STARTING_BALANCE,
      picks: [
        { ticker: "AAPL", choice: "beat", allocation_pct: 20 },
        { ticker: "JPM", choice: "hold", allocation_pct: 20 },
        { ticker: "XOM", choice: "hold", allocation_pct: 20 },
        { ticker: "UNH", choice: "hold", allocation_pct: 20 },
        { ticker: "CAT", choice: "hold", allocation_pct: 20 },
      ],
      slateTickers: SLATE,
      stockReturns: {
        AAPL: 0.1,
        JPM: 0,
        XOM: 0,
        UNH: 0,
        CAT: 0,
      },
      sp500Return: 0,
    });
    expect(result.equityAfter).toBeCloseTo(10_200, 6);
    expect(result.dollarGapVsSp500).toBeCloseTo(200, 6);
    expect(result.attributions[0].dollar_vs_sp500).toBeCloseTo(200, 6);
  });

  it("trail applies S&P 500 return even when stock rallies", () => {
    const result = settlePortfolio({
      equityBefore: STARTING_BALANCE,
      picks: [{ ticker: "AAPL", choice: "trail", allocation_pct: 20 }],
      slateTickers: SLATE,
      stockReturns: { AAPL: 0.1 },
      sp500Return: 0.01,
    });
    // 20% trail @ bench 1% + 80% remainder @ bench 1% = +1% overall
    expect(result.equityAfter).toBeCloseTo(10_100, 6);
    expect(result.dollarGapVsSp500).toBeCloseTo(0, 6);
  });

  it("starting balances are $10,000", () => {
    expect(startingBalances()).toEqual({
      you: 10_000,
      claude: 10_000,
      sp500: 10_000,
    });
  });

  it("default Claude picks use 20%", () => {
    const picks = defaultClaudePicks(SLATE, { AAPL: "beat" });
    expect(picks).toHaveLength(5);
    expect(picks[0]).toEqual({ ticker: "AAPL", choice: "beat", allocation_pct: 20 });
    expect(picks[1].choice).toBe("hold");
  });
});
