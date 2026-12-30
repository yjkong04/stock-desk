import { describe, expect, it } from "vitest";
import { BENCHMARK_LABEL, HOOK } from "@/lib/constants";
import { buildShareText, resultSquare, twitterIntentUrl } from "@/lib/share";

describe("share card", () => {
  it("matches the required X copy shape without SPY", () => {
    const text = buildShareText({
      dayNumber: 3,
      dollarGapVsSp500: 420,
      beatClaude: 4,
      squares: ["🟩", "🟥", "⬛", "🟩", "🟩"],
    });
    expect(text.startsWith(HOOK)).toBe(true);
    expect(text).toContain("StockDesk Day 3");
    expect(text).toContain(`+$420 vs ${BENCHMARK_LABEL}`);
    expect(text).toContain("beat Claude 4/5");
    expect(text).toContain("Can you beat me?");
    expect(text).toContain("🟩🟥⬛🟩🟩");
    expect(text).not.toContain("SPY");
  });

  it("builds a twitter intent URL", () => {
    const url = twitterIntentUrl("hello");
    expect(url).toBe("https://twitter.com/intent/tweet?text=hello");
  });

  it("maps result squares without spoiling tickers", () => {
    expect(resultSquare(10, "beat")).toBe("🟩");
    expect(resultSquare(-5, "beat")).toBe("🟥");
    expect(resultSquare(0, "hold")).toBe("⬛");
  });
});
