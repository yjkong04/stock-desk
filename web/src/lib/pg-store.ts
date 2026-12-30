import { Pool, PoolClient } from "pg";
import { STARTING_BALANCE } from "./constants";
import { Balances, emptyStreak, PickInput } from "./game";
import type { ClaimResult, EquityRow, EventRow, Evidence, LockResult, Player, SettledSlate, Slate, Store, StoredPick, WeekEntry } from "./store";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Row = Record<string, any>;

const iso = (d: Date | string | null) => (d === null ? null : new Date(d).toISOString());
const toPlayer = (r: Row): Player => ({ id: r.id, handle: r.handle, email: r.email, claimed_at: iso(r.claimed_at) });
const toPick = (r: Row): StoredPick => ({
  ticker: r.ticker,
  choice: r.choice,
  allocation_pct: r.allocation_pct,
  entry_amount: r.entry_amount,
  locked_at: iso(r.locked_at)!,
});
const toBalances = (r: Row, prefix = ""): Balances => ({
  you: r[`${prefix}you_value`] ?? STARTING_BALANCE,
  claude: r[`${prefix}claude_value`] ?? STARTING_BALANCE,
  sp500: r[`${prefix}sp500_value`] ?? STARTING_BALANCE,
});

const SLATE_SQL = `SELECT s.id, s.session_date::text AS session_date, s.locks_at,
  (SELECT COUNT(*) FROM slates o WHERE o.session_date <= s.session_date) AS number FROM slates s`;
const SETTLED = `EXISTS (SELECT 1 FROM settlements x WHERE x.slate_id = s.id)`;

export class PgStore implements Store {
  readonly mode = "live" as const;
  readonly pool: Pool;

  constructor(url: string) {
    this.pool = new Pool({ connectionString: url, max: 5, idleTimeoutMillis: 10_000, connectionTimeoutMillis: 10_000 });
    this.pool.on("error", (e) => console.error("[stockdesk] idle database connection error:", e.message));
  }

  now() {
    return new Date();
  }
  today() {
    return new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
  }

  private async q(sql: string, params: unknown[] = [], c: Pool | PoolClient = this.pool): Promise<Row[]> {
    return (await c.query(sql, params)).rows;
  }

  async getPlayer(id: string) {
    const [r] = await this.q("SELECT * FROM players WHERE id = $1", [id]);
    return r ? toPlayer(r) : null;
  }

  async ensurePlayer(id: string) {
    await this.q("INSERT INTO players (id) VALUES ($1) ON CONFLICT (id) DO NOTHING", [id]);
    return (await this.getPlayer(id))!;
  }

  async claim(id: string, handle: string, email: string | null): Promise<ClaimResult> {
    try {
      const [r] = await this.q(
        "UPDATE players SET handle = $2, email = $3, claimed_at = NOW() WHERE id = $1 AND claimed_at IS NULL RETURNING *",
        [id, handle, email],
      );
      return r ? { ok: true, player: toPlayer(r) } : { ok: false, reason: "claimed" };
    } catch (e) {
      const err = e as { code?: string; constraint?: string };
      if (err.code === "23505") return { ok: false, reason: err.constraint?.includes("email") ? "email_taken" : "handle_taken" };
      throw e;
    }
  }

  private async slate(where: string, params: unknown[] = []): Promise<Slate | null> {
    const [s] = await this.q(`${SLATE_SQL} ${where} LIMIT 1`, params);
    if (!s) return null;
    const cards = await this.q(
      `SELECT c.ticker, COALESCE(u.name, c.ticker) AS name, c.sector, c.selection_bucket, c.selection_reason,
         c.claude_call, c.thesis, c.evidence_json, c.invalidation, c.confidence, c.risks_json
       FROM slate_cards c LEFT JOIN universe_companies u ON u.ticker = c.ticker
       WHERE c.slate_id = $1 ORDER BY c.ticker`,
      [s.id],
    );
    return {
      id: Number(s.id),
      number: Number(s.number),
      session_date: s.session_date,
      locks_at: iso(s.locks_at)!,
      cards: cards.map(({ evidence_json, risks_json, ...c }) => ({ ...c, evidence: (evidence_json ?? []) as Evidence[], risks: (risks_json ?? []) as string[] }) as Slate["cards"][number]),
    };
  }

  private async settled(where: string, params: unknown[] = []): Promise<SettledSlate | null> {
    const slate = await this.slate(where, params);
    if (!slate) return null;
    const rows = await this.q("SELECT ticker, stock_return, sp500_return FROM settlements WHERE slate_id = $1", [slate.id]);
    if (!rows.length) return null;
    return { ...slate, sp500_return: rows[0].sp500_return, returns: Object.fromEntries(rows.map((r) => [r.ticker, r.stock_return])) };
  }

  latestSlate() {
    return this.slate("ORDER BY s.session_date DESC");
  }
  getSlate(id: number) {
    return this.slate("WHERE s.id = $1", [id]);
  }
  latestSettled() {
    return this.settled(`WHERE ${SETTLED} ORDER BY s.session_date DESC`);
  }
  settledOn(date: string) {
    return this.settled(`WHERE s.session_date = $1 AND ${SETTLED}`, [date]);
  }

  async getPicks(id: string, slateId: number) {
    return (await this.q("SELECT * FROM picks WHERE player_id = $1 AND slate_id = $2 ORDER BY ticker", [id, slateId])).map(toPick);
  }

  async hasPicks(id: string) {
    return (await this.q("SELECT 1 FROM picks WHERE player_id = $1 LIMIT 1", [id])).length > 0;
  }

  async lockPicks(id: string, slateId: number, picks: PickInput[], event: EventRow): Promise<LockResult> {
    const c = await this.pool.connect();
    try {
      await c.query("BEGIN");
      await c.query("INSERT INTO players (id) VALUES ($1) ON CONFLICT (id) DO NOTHING", [id]);
      // Serializes submissions from one player, so two disjoint sets can't both pass the check.
      await c.query("SELECT id FROM players WHERE id = $1 FOR UPDATE", [id]);
      const [slate] = await this.q("SELECT locks_at <= clock_timestamp() AS locked FROM slates WHERE id = $1 FOR SHARE", [slateId], c);
      const existing = await this.q("SELECT 1 FROM picks WHERE player_id = $1 AND slate_id = $2 LIMIT 1", [id, slateId], c);
      if (!slate || slate.locked || existing.length) {
        await c.query("ROLLBACK");
        return { ok: false, reason: !slate || slate.locked ? "locked" : "already" };
      }
      const [last] = await this.q("SELECT you_value FROM equity_daily WHERE player_id = $1 ORDER BY session_date DESC LIMIT 1", [id], c);
      const equity: number = last?.you_value ?? STARTING_BALANCE;
      const rows = await this.q(
        `INSERT INTO picks (player_id, slate_id, ticker, choice, allocation_pct, entry_amount)
         SELECT $1, $2, t, ch, a, $6::float8 * a / 100 FROM unnest($3::text[], $4::text[], $5::int[]) AS v(t, ch, a)
         RETURNING *`,
        [id, slateId, picks.map((p) => p.ticker), picks.map((p) => p.choice), picks.map((p) => p.allocation_pct), equity],
        c,
      );
      await this.addEvent(event, c);
      await c.query("COMMIT");
      return { ok: true, picks: rows.map(toPick) };
    } catch (e) {
      await c.query("ROLLBACK").catch(() => undefined);
      throw e;
    } finally {
      c.release();
    }
  }

  async equity(id: string): Promise<EquityRow[]> {
    const rows = await this.q(
      `SELECT session_date::text AS session_date, season_week, you_value, claude_value, sp500_value,
         benchmark_remainder_pct, played FROM equity_daily WHERE player_id = $1 ORDER BY session_date`,
      [id],
    );
    return rows.map((r) => ({
      ...toBalances(r),
      session_date: r.session_date,
      season_week: r.season_week,
      remainder_pct: r.benchmark_remainder_pct,
      played: r.played,
    }));
  }

  async streak(id: string) {
    const [r] = await this.q(
      "SELECT current, best, last_played_session::text AS last_played_session FROM streaks WHERE player_id = $1",
      [id],
    );
    return r ? { current: r.current, best: r.best, last_played_session: r.last_played_session } : emptyStreak();
  }

  async allSettled(from: string, until: string) {
    const open = await this.q(`SELECT 1 FROM slates s WHERE s.session_date >= $1 AND s.session_date < $2 AND NOT ${SETTLED} LIMIT 1`, [from, until]);
    return open.length === 0;
  }

  async weekEntries(week: string, monday: string): Promise<WeekEntry[]> {
    const rows = await this.q(
      `WITH w AS (
         SELECT DISTINCT ON (player_id) player_id, you_value, claude_value, sp500_value,
           COUNT(*) FILTER (WHERE played) OVER (PARTITION BY player_id) AS days_played
         FROM equity_daily WHERE season_week = $1 ORDER BY player_id, session_date DESC)
       SELECT w.*, p.handle, COALESCE(k.current, 0) AS streak,
         b.you_value AS b_you_value, b.claude_value AS b_claude_value, b.sp500_value AS b_sp500_value
       FROM w JOIN players p ON p.id = w.player_id
       LEFT JOIN streaks k ON k.player_id = w.player_id
       LEFT JOIN LATERAL (
         SELECT you_value, claude_value, sp500_value FROM equity_daily e
         WHERE e.player_id = w.player_id AND e.session_date < $2 ORDER BY e.session_date DESC LIMIT 1) b ON TRUE
       WHERE w.days_played > 0`,
      [week, monday],
    );
    return rows.map((r) => ({
      player_id: r.player_id,
      handle: r.handle,
      start: toBalances(r, "b_"),
      end: toBalances(r),
      days_played: Number(r.days_played),
      streak: r.streak,
    }));
  }

  async addEvent(e: EventRow, c: Pool | PoolClient = this.pool) {
    await c.query("INSERT INTO events (player_id, event_name, payload_json) VALUES ($1, $2, $3)", [
      e.player_id,
      e.event_name,
      JSON.stringify(e.payload),
    ]);
  }
}
