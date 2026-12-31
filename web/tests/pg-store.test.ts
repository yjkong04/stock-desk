/** Runs only with HOSTED_TEST_DATABASE_URL pointing at a throwaway database. It truncates the game tables. */
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import { isoSeasonWeek, previousWeekStart, weekStart } from "@/lib/game";
import { PgStore } from "@/lib/pg-store";
import { claimPlayer, getLeaderboard, getToday, submitPicks, trackEvent } from "@/lib/service";

const url = process.env.HOSTED_TEST_DATABASE_URL;
const T = ["AAA", "BBB", "CCC", "DDD", "EEE"];

describe.skipIf(!url)("PgStore", () => {
  const store = new PgStore(url ?? "");
  const q = async (sql: string, p: unknown[] = []) => (await store.pool.query(sql, p)).rows;
  const today = store.today();
  const monday = weekStart(today);
  const week = isoSeasonWeek(today);

  async function slate(date: string, locksIn: string) {
    const [{ id }] = await q(`INSERT INTO slates (session_date, locks_at, selection_seed) VALUES ($1, NOW() + $2::interval, 18446744073709551615) RETURNING id`, [date, locksIn]);
    for (const t of T) {
      await q(`INSERT INTO slate_cards VALUES ($1, $2, $2, 'Energy', 'anchor', 'Why', 'trail', 'Thesis', '[{"url":"https://e.example","claim":"c"}]', 'Inv', 'low', '["risk"]')`, [id, t]);
    }
    return Number(id);
  }
  const equity = (id: string, date: string, w: string, you: number, played = true) =>
    q("INSERT INTO equity_daily VALUES ($1, $2, $3, $4, 10000, 10000, 50, $5)", [id, date, w, you, played]);

  beforeEach(async () => {
    await q(readFileSync(new URL("../../db/hosted_schema.sql", import.meta.url), "utf8"));
    await q("TRUNCATE slates, players, universe_companies, events CASCADE");
  });
  afterAll(() => store.pool.end());

  it("works on an empty database", async () => {
    const t = await getToday(store, randomUUID());
    expect(t.today).toBeNull();
    expect((await getLeaderboard(store, randomUUID())).rows).toEqual([]);
  });

  it("locks one set of picks under concurrency, then claims once", async () => {
    await slate("2099-01-05", "1 day");
    await q("INSERT INTO universe_companies VALUES ('AAA', 'AAA', 'Alpha', 'Energy', 1e10)");
    const id = randomUUID();
    const results = await Promise.allSettled([
      submitPicks(store, id, { picks: [{ ticker: "AAA", choice: "beat", allocation_pct: 50 }] }),
      submitPicks(store, id, { picks: [{ ticker: "BBB", choice: "beat", allocation_pct: 50 }] }),
    ]);
    expect(results.filter((r) => r.status === "fulfilled")).toHaveLength(1);
    expect(await q("SELECT entry_amount FROM picks")).toEqual([{ entry_amount: 5000 }]);
    expect(await q("SELECT event_name FROM events")).toEqual([{ event_name: "picks_locked" }]);
    const t = await getToday(store, id);
    expect(t.today!.cards[0]).toMatchObject({ name: "Alpha", risks: ["risk"], evidence: [{ claim: "c" }] });
    expect(t.today!.player_picks).toHaveLength(1);

    await claimPlayer(store, id, { handle: "alpha", email: "a@example.com" });
    await expect(claimPlayer(store, id, { handle: "beta" })).rejects.toThrow(/already/);
    const other = randomUUID();
    await submitPicks(store, other, { picks: [{ ticker: "CCC", choice: "trail" }] });
    await expect(claimPlayer(store, other, { handle: "ALPHA" })).rejects.toThrow(/taken/);
    await expect(claimPlayer(store, other, { handle: "gamma", email: "A@example.com" })).rejects.toThrow(/email/);
    await trackEvent(store, randomUUID(), { event_name: "page_view" });
  });

  it("re-checks the lock inside the transaction and rolls back failures", async () => {
    const id = randomUUID();
    const ev = { player_id: id, event_name: "picks_locked", payload: {} };
    const closed = await slate("2020-01-06", "-1 minute");
    expect(await store.lockPicks(id, closed, [{ ticker: "AAA", choice: "beat", allocation_pct: 20 }], ev)).toEqual({ ok: false, reason: "locked" });
    const open = await slate("2099-01-05", "1 day");
    await expect(store.lockPicks(id, open, [{ ticker: "AAA", choice: "beat", allocation_pct: 20 }, { ticker: "ZZZ", choice: "beat", allocation_pct: 20 }], ev)).rejects.toThrow();
    expect(await q("SELECT 1 FROM picks")).toEqual([]);
  });

  it("reports last week's standings", async () => {
    const last = previousWeekStart(today);
    const sid = await slate(last, "-7 days");
    const id = randomUUID();
    await store.ensurePlayer(id);
    await equity(id, last, isoSeasonWeek(last), 10100);
    expect((await getLeaderboard(store, id)).previous_week).toMatchObject({ week_start: last, final: false });
    await q("INSERT INTO settlements (slate_id, ticker, stock_return, sp500_return) VALUES ($1, 'AAA', 0.02, 0)", [sid]);
    const prev = (await getLeaderboard(store, id)).previous_week!;
    expect(prev.final).toBe(true);
    expect(prev.rows[0].week_value).toBeCloseTo(10100);
  });

  it("reads verdicts and the rebased weekly leaderboard", async () => {
    const sid = await slate(monday, "-1 day");
    for (const t of T) await q("INSERT INTO settlements (slate_id, ticker, stock_return, sp500_return) VALUES ($1, $2, 0.02, 0)", [sid, t]);
    const [vet, late] = [randomUUID(), randomUUID()];
    for (const id of [vet, late]) {
      await store.ensurePlayer(id);
      await q("INSERT INTO picks (player_id, slate_id, ticker, choice, allocation_pct, entry_amount) VALUES ($1, $2, 'AAA', 'beat', 50, 0)", [id, sid]);
    }
    await equity(vet, "2020-01-06", "2020-W02", 20000);
    await equity(vet, monday, week, 20200);
    await equity(late, monday, week, 10300);
    await q("INSERT INTO streaks VALUES ($1, 2, 3, $2)", [vet, monday]);

    const t = await getToday(store, vet);
    expect(t.yesterday!.dollar_gap_vs_sp500).toBeCloseTo(200);
    expect(t.yesterday!.beat_claude).toBe(1);
    expect(t.streak).toEqual({ current: 2, best: 3, last_played_session: monday });
    expect(t.today!.locked).toBe(true);
    expect((await getToday(store, randomUUID())).recap!.session_date).toBe(monday);

    const { rows } = await getLeaderboard(store, late);
    expect(rows.map((r) => [r.is_you, Math.round(r.week_value), r.days_played, r.streak])).toEqual([[true, 10300, 1, 0], [false, 10100, 1, 2]]);
  });
});
