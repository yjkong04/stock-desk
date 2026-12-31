import { beforeEach, describe, expect, it, vi } from "vitest";
import { POST as claim } from "@/app/api/claim/route";
import { POST as demo } from "@/app/api/demo/route";
import { POST as events } from "@/app/api/events/route";
import { GET as leaderboard } from "@/app/api/leaderboard/route";
import { POST as picks } from "@/app/api/picks/route";
import { GET as practice, POST as practicePick } from "@/app/api/practice/route";
import { GET as today } from "@/app/api/today/route";
import history from "@/data/history.json";
import { DISCLAIMER, PLAYER_COOKIE } from "@/lib/constants";
import { getStore, setStore } from "@/lib/db";
import { demoSlates } from "@/lib/demo-data";
import { MAX_PLAYERS, MemoryStore } from "@/lib/memory-store";
import { PgStore } from "@/lib/pg-store";
import { _resetRateLimits } from "@/lib/rate-limit";
import { newSessionToken, playerIdFor } from "@/lib/session";

type Handler = (r: Request) => Promise<Response>;
let store: MemoryStore;
let token: string;
let me: string;

async function call(h: Handler, body?: unknown, opts: { token?: string | null; headers?: Record<string, string> } = {}) {
  const t = opts.token === undefined ? token : opts.token;
  const headers: Record<string, string> = { ...(t ? { cookie: `${PLAYER_COOKIE}=${t}` } : {}), ...opts.headers };
  const res = await h(new Request("http://localhost/api", body === undefined ? { headers } : { method: "POST", headers, body: typeof body === "string" ? body : JSON.stringify(body) }));
  return { status: res.status, body: await res.json(), cookie: res.headers.get("set-cookie") ?? "", headers: res.headers };
}
const pick = (ticker: string, allocation_pct?: unknown, choice = "beat") => ({ ticker, choice, allocation_pct });
const tokenOf = (cookie: string) => cookie.split(";")[0].split("=")[1];

beforeEach(async () => {
  store = new MemoryStore();
  setStore(store);
  _resetRateLimits();
  token = newSessionToken();
  me = await playerIdFor(token);
});

describe("store selection", () => {
  it("uses Postgres with DATABASE_URL and a labeled preview without it", async () => {
    setStore(undefined);
    vi.stubEnv("DATABASE_URL", "postgresql://u:p@localhost:1/x");
    const live = getStore();
    expect(live.mode).toBe("live");
    expect((await call(demo, { as: "returning" })).status).toBe(404);
    await (live as PgStore).pool.end();
    setStore(undefined);
    vi.stubEnv("DATABASE_URL", "");
    const log = vi.spyOn(console, "info").mockImplementation(() => undefined);
    expect(getStore().mode).toBe("demo");
    expect(log.mock.calls[0][0]).toMatch(/Local preview mode/);
    log.mockRestore();
    vi.unstubAllEnvs();
  });
});

describe("identity", () => {
  it("issues an httpOnly token on first visit without storing a player", async () => {
    const before = store.players.size;
    const r = await call(today, undefined, { token: null });
    expect(r.cookie).toMatch(/HttpOnly/i);
    expect(tokenOf(r.cookie)).toMatch(/^[0-9a-f]{64}$/);
    expect(store.players.size).toBe(before);
    expect((await call(today, undefined, { token: tokenOf(r.cookie) })).cookie).toBe("");
  });
  it("does not accept a raw player id as a session", async () => {
    store.seedHistory(me);
    const r = await call(today, undefined, { token: me });
    expect(r.body.player.has_played).toBe(false);
    expect(r.cookie).not.toBe("");
  });
  it("rejects cross-site posts", async () => {
    expect((await call(picks, { picks: [pick("MSFT")] }, { headers: { origin: "https://evil.example" } })).status).toBe(403);
  });
});

describe("GET /api/today", () => {
  it("gives a new visitor $10,000, five cards and no invented result", async () => {
    const { status, body } = await call(today);
    expect(status).toBe(200);
    expect(body.hook).toBe("Your stock picks probably lose to the S&P 500.");
    expect(body.disclaimer).toBe(DISCLAIMER);
    expect(body.balances).toEqual({ you: 10000, claude: 10000, sp500: 10000 });
    expect(body.yesterday).toBeNull();
    expect(body.recap.cards).toHaveLength(5);
    expect(body.today.locked).toBe(false);
    expect(body.today.cards).toHaveLength(5);
    expect(body.today.cards[0].question).toBe("Will MSFT beat the S&P 500 by the next open?");
    expect(JSON.stringify(body)).not.toContain("SPY");
    expect(JSON.stringify(body.today)).not.toContain("sp500_return");
  });
  it("builds the verdict from the player's own prior equity", async () => {
    store.seedHistory(me);
    const { body } = await call(today);
    const [d1, d2] = await store.equity(me);
    const s = demoSlates()[1];
    const v = body.yesterday;
    expect(v.session_date).toBe(s.session_date);
    expect(v.dollar_gap_vs_sp500).toBeCloseTo(d2.you - d1.you * (1 + s.sp500_return), 6);
    expect(v.attributions[0].dollar_vs_sp500).toBeCloseTo(d1.you * 0.35 * (s.returns.AMZN - s.sp500_return), 6);
    expect(v.beat_claude).toBe(v.attributions.filter((a: { beat_claude: boolean }) => a.beat_claude).length);
    expect(v.beat_claude).toBeGreaterThan(0);
    expect(v.share_text).toContain("StockDesk Day 2");
    for (const c of body.today.cards) expect(v.share_text).not.toContain(c.ticker);
    expect(body.recap).toBeNull();
  });
  it("scrubs the benchmark ticker from model text", async () => {
    const c = store.slates[2].cards[0];
    c.thesis = "Beats $SPY";
    c.risks = ["SPY rallies"];
    c.evidence = [{ url: "https://x.example/quote/spy", claim: "a" }, { url: "javascript:alert(1)", claim: "b" }];
    const card = (await call(today)).body.today.cards[0];
    expect(card.thesis).toBe("Beats S&P 500");
    expect(card.risks).toEqual(["S&P 500 rallies"]);
    expect(card.evidence).toEqual([]);
  });
  it("handles an empty database", async () => {
    setStore(new MemoryStore([], false));
    const r = await call(today);
    expect(r.status).toBe(200);
    expect(r.body.today).toBeNull();
    expect((await call(picks, { picks: [pick("MSFT")] })).status).toBe(404);
  });
});

describe("POST /api/picks", () => {
  it("locks picks, defaults to 20%, and records sizing", async () => {
    const r = await call(picks, { slate_id: 3, picks: [pick("MSFT"), pick("nvda", 35, "trail")] });
    expect(r.status).toBe(200);
    expect(r.body.remainder_pct).toBe(45);
    expect(r.body.picks[0]).toMatchObject({ allocation_pct: 20, entry_amount: 2000 });
    expect(store.events.at(-1)).toMatchObject({ player_id: me, event_name: "picks_locked", payload: { changed_defaults: true, sizing_distribution: { 20: 1, 35: 1 } } });
    expect((await call(today)).body.today.player_picks).toHaveLength(2);
    expect((await call(picks, { picks: [pick("PG")] })).status).toBe(409);
  });
  it.each([
    ["over 100%", [pick("MSFT", 50), pick("NVDA", 50), pick("PG", 5)]],
    ["over 50%", [pick("MSFT", 55)]],
    ["negative", [pick("MSFT", -5)]],
    ["off step", [pick("MSFT", 12)]],
    ["string", [pick("MSFT", "20")]],
    ["null", [pick("MSFT", null)]],
    ["duplicate", [pick("MSFT", 10), pick("MSFT", 10)]],
    ["unknown", [pick("AAPL", 10)]],
    ["bad choice", [pick("MSFT", 10, "short")]],
    ["empty", []],
    ["not a list", "MSFT"],
  ])("rejects %s", async (_, list) => {
    expect((await call(picks, { picks: list })).status).toBe(400);
    expect(await store.hasPicks(me)).toBe(false);
  });
  it("rejects malformed bodies and unknown slates", async () => {
    expect((await call(picks, "{nope")).status).toBe(400);
    expect((await call(picks, { slate_id: "3", picks: [pick("MSFT")] })).status).toBe(400);
    expect((await call(picks, { slate_id: 99, picks: [pick("MSFT")] })).status).toBe(404);
  });
  it("rejects submissions at or after locks_at", async () => {
    expect((await call(picks, { slate_id: 1, picks: [pick("AAPL")] })).status).toBe(409);
    store.clock = new Date(store.slates[2].locks_at);
    expect((await call(picks, { picks: [pick("MSFT")] })).status).toBe(409);
    expect((await call(today)).body.today.locked).toBe(true);
  });
  it("settles into a verdict", async () => {
    await call(picks, { picks: [pick("PG", 40)] });
    store.settle(3);
    const { body } = await call(today);
    expect(body.yesterday.remainder_pct).toBe(60);
    expect(body.streak.current).toBe(1);
    expect(body.balances.you).toBeGreaterThan(body.balances.sp500);
  });
  it("rate limits per player and per IP", async () => {
    for (let i = 0; i < 20; i++) await call(picks, {});
    const r = await call(picks, {});
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    let last = r;
    for (let i = 0; i < 181; i++) last = await call(picks, {}, { token: null, headers: { "x-forwarded-for": `10.0.0.${i}` } });
    expect(last.status).toBe(429);
  });
});

describe("POST /api/claim", () => {
  it("requires locked picks, then claims once and keeps history", async () => {
    expect((await call(claim, { handle: "newbie" })).status).toBe(409);
    store.seedHistory(me);
    const before = (await call(today)).body;
    expect((await call(claim, { handle: "x" })).status).toBe(400);
    expect((await call(claim, { handle: "newbie", email: "nope" })).status).toBe(400);
    expect((await call(claim, { handle: "ATLAS" })).status).toBe(409);
    const r = await call(claim, { handle: "newbie", email: "A@example.com" });
    expect(r.status).toBe(200);
    expect(JSON.stringify(r.body)).not.toContain("example.com");
    const after = (await call(today)).body;
    expect(after.player).toMatchObject({ handle: "newbie", claimed: true });
    expect(after.balances).toEqual(before.balances);
    expect(after.streak).toEqual(before.streak);
    expect(store.events.at(-1)?.event_name).toBe("handle_claimed");
    expect((await call(claim, { handle: "other" })).status).toBe(409);
  });
  it("is rate limited", async () => {
    for (let i = 0; i < 10; i++) await call(claim, {});
    expect((await call(claim, {})).status).toBe(429);
  });
});

describe("/api/practice", () => {
  it("hides answers, settles each pick, and leaves live state alone", async () => {
    const { status, body } = await call(practice);
    expect(status).toBe(200);
    expect(body.seconds).toBe(60);
    expect(new Set(body.cards.map((c: { id: string }) => c.id)).size).toBe(5);
    expect(JSON.stringify(body)).not.toMatch(/ticker|session_date|return/);
    const card = history.practice.find((c) => c.id === body.cards[0].id)!;
    const r = await call(practicePick, { card_id: card.id, choice: "beat" });
    expect(r.body.result).toMatchObject({ ticker: card.ticker, session_date: card.session_date, correct: card.stock_return > card.sp500_return });
    expect(r.body.result.dollar_vs_sp500).toBeCloseTo(2000 * (card.stock_return - card.sp500_return), 8);
    expect(await store.getPlayer(me)).toBeNull();
    expect((await call(practicePick, { card_id: "nope", choice: "beat" })).status).toBe(400);
    expect((await call(practicePick, { card_id: card.id, choice: "hold" })).status).toBe(400);
  });
});

describe("GET /api/leaderboard", () => {
  it("ranks the week and hides ids", async () => {
    store.seedHistory(me);
    const { status, body } = await call(leaderboard);
    expect(status).toBe(200);
    expect(body.season_week).toBe("2026-W49");
    expect(body.previous_week).toBeNull();
    expect(body.rows).toHaveLength(4);
    expect(body.rows.filter((r: { is_you: boolean }) => r.is_you)).toHaveLength(1);
    const gaps = body.rows.map((r: { gap_vs_sp500: number }) => r.gap_vs_sp500);
    expect(gaps).toEqual([...gaps].sort((a, b) => b - a));
    expect(JSON.stringify(body)).not.toContain(me);
    store.seedHistory("someone-else");
    expect((await call(leaderboard)).body.rows).toHaveLength(4);
  });
  it("keeps last week's board so its Friday result is shown", async () => {
    const [a, b] = demoSlates();
    const friday = { ...a, session_date: "2026-11-27" };
    const s = new MemoryStore([friday, b], false);
    await s.ensurePlayer(me);
    setStore(s);
    s.equities.set(me, [{ session_date: "2026-11-25", season_week: "2026-W48", you: 10100, claude: 10000, sp500: 10000, remainder_pct: 0, played: true }]);
    let board = (await call(leaderboard)).body;
    expect(board.rows).toEqual([]);
    expect(board.previous_week).toMatchObject({ season_week: "2026-W48", week_start: "2026-11-23", final: false });
    s.settle(friday.id);
    board = (await call(leaderboard)).body;
    expect(board.previous_week.final).toBe(true);
    expect(board.previous_week.rows[0].week_value).toBeCloseTo(10100 * (1 + a.sp500_return));
  });
  it("rebases carried balances so a latecomer can win", async () => {
    const s = new MemoryStore(demoSlates(), false);
    setStore(s);
    const row = (session_date: string, season_week: string, you: number) => ({ session_date, season_week, you, claude: 10000, sp500: 10000, remainder_pct: 0, played: true });
    s.equities.set("vet", [row("2026-11-27", "2026-W48", 20000), row("2026-11-30", "2026-W49", 20200)]);
    s.equities.set(me, [row("2026-12-01", "2026-W49", 10200)]);
    s.equities.set("gone", [row("2026-11-27", "2026-W48", 30000)]);
    const { rows } = (await call(leaderboard)).body;
    expect(rows).toHaveLength(2);
    expect(rows[0]).toMatchObject({ is_you: true, rank: 1 });
    expect(rows[1].week_value).toBeCloseTo(10100);
  });
});

describe("POST /api/events", () => {
  it.each(["page_view", "practice_started", "practice_completed", "picks_locked", "handle_claimed", "share_clicked"])("records %s", async (event_name) => {
    expect((await call(events, { event_name, payload: { path: "/", source: "server" } })).status).toBe(200);
    expect(store.events.at(-1)).toEqual({ player_id: me, event_name, payload: { path: "/", source: "client" } });
  });
  it("rejects unknown events and oversized payloads", async () => {
    expect((await call(events, { event_name: "nope" })).status).toBe(400);
    expect((await call(events, { event_name: "page_view", payload: { a: { b: 1 } } })).status).toBe(400);
    expect((await call(events, { event_name: "page_view", payload: { a: "x".repeat(101) } })).status).toBe(400);
    expect((await call(events, { event_name: "page_view", payload: { a: "x".repeat(9000) } })).status).toBe(413);
  });
  it("bounds preview memory", async () => {
    for (let i = 0; i < MAX_PLAYERS + 10; i++) await store.ensurePlayer(`p${i}`);
    expect(store.players.size).toBe(MAX_PLAYERS);
    expect((await call(leaderboard)).body.rows).toHaveLength(3);
  });
});

describe("POST /api/demo", () => {
  it("switches to a sample returning player", async () => {
    const r = await call(demo, { as: "returning" });
    expect((await call(today, undefined, { token: tokenOf(r.cookie) })).body.yesterday).not.toBeNull();
  });
});
