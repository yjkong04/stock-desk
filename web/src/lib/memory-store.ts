import { randomUUID } from "node:crypto";
import { DEMO_NOW, DEMO_RETURNING_PICKS, DEMO_RIVALS, demoSlates } from "./demo-data";
import { Balances, emptyStreak, isoSeasonWeek, PickInput, settleDay, startingBalances, StreakState } from "./game";
import type { ClaimResult, EquityRow, EventRow, LockResult, Player, SettledSlate, Slate, Store, StoredPick, WeekEntry } from "./store";

const MAX_EVENTS = 5000;
export const MAX_PLAYERS = 5000;
const pickKey = (playerId: string, slateId: number) => `${playerId}:${slateId}`;
const balancesOf = (r?: EquityRow): Balances => (r ? { you: r.you, claude: r.claude, sp500: r.sp500 } : startingBalances());
const publicSlate = ({ id, number, session_date, locks_at, cards }: SettledSlate): Slate => ({ id, number, session_date, locks_at, cards });

export class MemoryStore implements Store {
  readonly mode = "demo" as const;
  clock = new Date(DEMO_NOW);
  players = new Map<string, Player>();
  picks = new Map<string, StoredPick[]>();
  equities = new Map<string, EquityRow[]>();
  streaks = new Map<string, StreakState>();
  events: EventRow[] = [];
  slates: SettledSlate[];
  settled: Set<number>;
  private seeded = new Set<string>();

  constructor(slates = demoSlates(), seed = true) {
    this.slates = slates;
    this.settled = new Set(seed ? slates.slice(0, -1).map((s) => s.id) : []);
    if (seed) {
      for (const rival of DEMO_RIVALS) {
        const id = randomUUID();
        this.seeded.add(id);
        this.players.set(id, { id, handle: rival.handle, email: null, claimed_at: DEMO_NOW });
        this.seedHistory(id, rival.picks);
      }
    }
  }

  now() {
    return this.clock;
  }
  today() {
    return this.slates.at(-1)?.session_date ?? DEMO_NOW.slice(0, 10);
  }

  /** Give a preview player the history of someone who played the settled slates. */
  seedHistory(playerId: string, history: PickInput[][] = DEMO_RETURNING_PICKS) {
    this.player(playerId);
    history.forEach((picks, i) => {
      const slate = this.slates[i];
      this.picks.set(pickKey(playerId, slate.id), this.rows(playerId, picks, slate.locks_at));
      this.settlePlayer(playerId, slate);
    });
  }

  settle(slateId: number) {
    const slate = this.slates.find((s) => s.id === slateId)!;
    if (this.settled.has(slateId)) return;
    this.settled.add(slateId);
    for (const id of this.players.keys()) {
      if (this.equities.has(id) || this.picks.has(pickKey(id, slateId))) this.settlePlayer(id, slate);
    }
  }

  private settlePlayer(id: string, slate: SettledSlate) {
    const rows = this.equities.get(id) ?? [];
    const r = settleDay({
      sessionDate: slate.session_date,
      balances: balancesOf(rows.at(-1)),
      picks: this.picks.get(pickKey(id, slate.id)) ?? [],
      calls: Object.fromEntries(slate.cards.map((c) => [c.ticker, c.claude_call])),
      stockReturns: slate.returns,
      sp500Return: slate.sp500_return,
      streak: this.streaks.get(id) ?? emptyStreak(),
    });
    this.equities.set(id, [
      ...rows,
      { ...r.balances, session_date: slate.session_date, season_week: isoSeasonWeek(slate.session_date), remainder_pct: r.remainderPct, played: r.played },
    ]);
    this.streaks.set(id, r.streak);
  }

  private rows(id: string, picks: PickInput[], lockedAt: string): StoredPick[] {
    const equity = balancesOf(this.equities.get(id)?.at(-1)).you;
    return picks.map((p) => ({ ...p, entry_amount: (equity * p.allocation_pct) / 100, locked_at: lockedAt }));
  }

  private player(id: string): Player {
    let p = this.players.get(id);
    if (!p) {
      if (this.players.size >= MAX_PLAYERS) this.evictOldest();
      this.players.set(id, (p = { id, handle: null, email: null, claimed_at: null }));
    }
    return p;
  }

  private evictOldest() {
    for (const id of this.players.keys()) {
      if (this.seeded.has(id)) continue;
      this.forget(id);
      return;
    }
  }

  forget(id: string) {
    this.players.delete(id);
    this.equities.delete(id);
    this.streaks.delete(id);
    for (const s of this.slates) this.picks.delete(pickKey(id, s.id));
  }

  async getPlayer(id: string) {
    return this.players.get(id) ?? null;
  }
  async ensurePlayer(id: string) {
    return this.player(id);
  }

  async claim(id: string, handle: string, email: string | null): Promise<ClaimResult> {
    if (this.players.get(id)?.claimed_at) return { ok: false, reason: "claimed" };
    for (const o of this.players.values()) {
      if (o.id === id) continue;
      if (o.handle?.toLowerCase() === handle.toLowerCase()) return { ok: false, reason: "handle_taken" };
      if (email && o.email?.toLowerCase() === email.toLowerCase()) return { ok: false, reason: "email_taken" };
    }
    const player = { id, handle, email, claimed_at: new Date().toISOString() };
    this.players.set(id, player);
    return { ok: true, player };
  }

  async latestSlate() {
    const s = this.slates.at(-1);
    return s ? publicSlate(s) : null;
  }
  async getSlate(id: number) {
    const s = this.slates.find((x) => x.id === id);
    return s ? publicSlate(s) : null;
  }
  async latestSettled() {
    return this.slates.filter((s) => this.settled.has(s.id)).at(-1) ?? null;
  }
  async settledOn(date: string) {
    return this.slates.find((s) => s.session_date === date && this.settled.has(s.id)) ?? null;
  }

  async getPicks(id: string, slateId: number) {
    return this.picks.get(pickKey(id, slateId)) ?? [];
  }
  async hasPicks(id: string) {
    return this.slates.some((s) => this.picks.has(pickKey(id, s.id)));
  }

  async lockPicks(id: string, slateId: number, picks: PickInput[], event: EventRow): Promise<LockResult> {
    const slate = this.slates.find((s) => s.id === slateId)!;
    if (new Date(slate.locks_at) <= this.now()) return { ok: false, reason: "locked" };
    if (this.picks.has(pickKey(id, slateId))) return { ok: false, reason: "already" };
    this.player(id);
    const rows = this.rows(id, picks, new Date().toISOString());
    this.picks.set(pickKey(id, slateId), rows);
    await this.addEvent(event);
    return { ok: true, picks: rows };
  }

  async equity(id: string) {
    return this.equities.get(id) ?? [];
  }
  async streak(id: string) {
    return this.streaks.get(id) ?? emptyStreak();
  }

  async allSettled(from: string, until: string) {
    return this.slates.every((s) => s.session_date < from || s.session_date >= until || this.settled.has(s.id));
  }

  async weekEntries(week: string, monday: string, viewer?: string): Promise<WeekEntry[]> {
    const out: WeekEntry[] = [];
    for (const [id, rows] of this.equities) {
      // Other visitors' sample histories would repeat the same row.
      if (this.seeded.size && viewer && id !== viewer && !this.seeded.has(id)) continue;
      const inWeek = rows.filter((r) => r.season_week === week);
      const played = inWeek.filter((r) => r.played).length;
      if (!played) continue;
      out.push({
        player_id: id,
        handle: this.players.get(id)?.handle ?? null,
        start: balancesOf(rows.filter((r) => r.session_date < monday).at(-1)),
        end: balancesOf(inWeek.at(-1)),
        days_played: played,
        streak: this.streaks.get(id)?.current ?? 0,
      });
    }
    return out;
  }

  async addEvent(event: EventRow) {
    this.events.push(event);
    if (this.events.length > MAX_EVENTS) this.events.shift();
  }
}
