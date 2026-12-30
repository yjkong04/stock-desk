import { beforeEach, describe, expect, it } from "vitest";
import {
  claimPlayer,
  getLeaderboard,
  getToday,
  lockPicks,
  publicPracticeCards,
  recordEvent,
  resetDemoStore,
  settlePracticePick,
} from "@/lib/db";
import { _resetRateLimits, rateLimit } from "@/lib/rate-limit";
import { BENCHMARK_LABEL, STARTING_BALANCE } from "@/lib/constants";

beforeEach(() => {
  resetDemoStore();
  _resetRateLimits();
});

describe("demo store + API-facing helpers", () => {
  it("serves today payload with S&P 500 wording and $10k start", async () => {
    const today = await getToday("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa");
    expect(today.starting_balance).toBe(STARTING_BALANCE);
    expect(today.benchmark).toBe(BENCHMARK_LABEL);
    expect(today.hook).toContain(BENCHMARK_LABEL);
    expect(today.disclaimer).toContain("Not investment advice");
    expect(JSON.stringify(today)).not.toContain("SPY");
    expect(today.today?.cards).toHaveLength(5);
    expect(today.yesterday?.attributions.length).toBeGreaterThan(0);
  });

  it("rejects over-100% allocations server-side", async () => {
    const today = await getToday("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb");
    const slateId = today.today!.slate_id;
    const tickers = today.today!.cards.map((c) => c.ticker);
    const result = await lockPicks({
      playerId: today.player.id,
      slateId,
      picks: tickers.map((t) => ({ ticker: t, choice: "beat" as const, allocation_pct: 30 })),
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error).toContain("100%");
      expect(result.error).toContain(BENCHMARK_LABEL);
      expect(result.error).not.toContain("SPY");
    }
  });

  it("rejects >50% and non-5% steps", async () => {
    const today = await getToday("cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    const slateId = today.today!.slate_id;
    const t0 = today.today!.cards[0].ticker;
    const hi = await lockPicks({
      playerId: today.player.id,
      slateId,
      picks: [{ ticker: t0, choice: "beat", allocation_pct: 55 }],
    });
    expect(hi.ok).toBe(false);

    const step = await lockPicks({
      playerId: today.player.id,
      slateId,
      picks: [{ ticker: t0, choice: "beat", allocation_pct: 17 }],
    });
    expect(step.ok).toBe(false);
  });

  it("locks valid picks once and refuses a second edit", async () => {
    const today = await getToday("dddddddd-dddd-4ddd-8ddd-dddddddddddd");
    const slateId = today.today!.slate_id;
    const picks = today.today!.cards.map((c) => ({
      ticker: c.ticker,
      choice: "beat" as const,
      allocation_pct: 20,
    }));
    const first = await lockPicks({ playerId: today.player.id, slateId, picks });
    expect(first.ok).toBe(true);
    if (first.ok) expect(first.remainder_pct).toBe(0);

    const second = await lockPicks({ playerId: today.player.id, slateId, picks });
    expect(second.ok).toBe(false);
  });

  it("records funnel events and claim", async () => {
    const today = await getToday("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee");
    const ev = await recordEvent({
      playerId: today.player.id,
      eventName: "page_view",
      payload: { path: "/" },
    });
    expect(ev.event_name).toBe("page_view");

    const claimed = await claimPlayer({
      playerId: today.player.id,
      handle: "yejin_test",
      email: "demo@example.com",
    });
    expect(claimed.ok).toBe(true);
  });

  it("practice settles vs S&P 500 without touching live balance helpers", async () => {
    const cards = publicPracticeCards();
    expect(cards).toHaveLength(5);
    expect(cards[0].prompt).toContain(BENCHMARK_LABEL);
    const result = await settlePracticePick({ cardId: cards[0].id, choice: "beat" });
    expect(result.ticker.length).toBeGreaterThan(0);
    expect(result).toHaveProperty("sp500_return");
  });

  it("weekly leaderboard lists seeded players from $10k world", async () => {
    const board = await getLeaderboard();
    expect(board.starting_balance).toBe(STARTING_BALANCE);
    expect(board.benchmark).toBe(BENCHMARK_LABEL);
    expect(board.rows.length).toBeGreaterThan(0);
    expect(board.rows[0].you_value).toBeGreaterThanOrEqual(board.rows.at(-1)!.you_value);
  });

  it("rate limit trips after the window fills", () => {
    for (let i = 0; i < 3; i++) {
      expect(rateLimit("test:ip", { limit: 3 }).ok).toBe(true);
    }
    expect(rateLimit("test:ip", { limit: 3 }).ok).toBe(false);
  });
});
