import { describe, expect, it } from "vitest";
import { buildShareText, resultSquare, twitterIntentUrl } from "@/lib/share";

describe("share card", () => {
  const text = buildShareText({ dayNumber: 12, dollarGapVsSp500: 84.2, beatClaude: 3, squares: ["🟩", "🟥", "🟩"] });
  it("matches the required wording with five squares", () => {
    expect(text).toBe("Your stock picks probably lose to the S&P 500. StockDesk Day 12 · +$84 vs S&P 500 · beat Claude 3/5. Can you beat me?\n🟩🟥🟩⬜⬜");
  });
  it("shows losses with a minus sign", () => {
    expect(buildShareText({ dayNumber: 1, dollarGapVsSp500: -20, beatClaude: 0, squares: [] })).toContain("· -$20 vs S&P 500");
  });
  it("builds an X intent URL", () => {
    const url = twitterIntentUrl(text);
    expect(url.startsWith("https://twitter.com/intent/tweet?text=")).toBe(true);
    expect(new URL(url).searchParams.get("text")).toBe(text);
  });
  it("colors squares by call", () => {
    expect(resultSquare("beat", 0.02, 0.01)).toBe("🟩");
    expect(resultSquare("trail", 0.02, 0.01)).toBe("🟥");
    expect(resultSquare("hold", 0.02, 0.01)).toBe("⬜");
  });
});
