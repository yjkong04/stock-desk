import type { Choice, Confidence } from "./constants";
import type { Balances, PickInput, StreakState } from "./game";

export type Evidence = { url: string; claim: string };

export type SlateCard = {
  ticker: string;
  name: string;
  sector: string;
  selection_bucket: string;
  selection_reason: string;
  claude_call: Choice;
  thesis: string;
  evidence: Evidence[];
  invalidation: string;
  confidence: Confidence;
  risks: string[];
};

export type Slate = {
  id: number;
  number: number; // 1 for the first published slate
  session_date: string;
  locks_at: string;
  cards: SlateCard[];
};

export type SettledSlate = Slate & { sp500_return: number; returns: Record<string, number> };

export type Player = { id: string; handle: string | null; email: string | null; claimed_at: string | null };
export type StoredPick = PickInput & { entry_amount: number; locked_at: string };
export type EquityRow = Balances & { session_date: string; season_week: string; remainder_pct: number; played: boolean };

export type WeekEntry = {
  player_id: string;
  handle: string | null;
  start: Balances;
  end: Balances;
  days_played: number;
  streak: number;
};

export type EventRow = { player_id: string | null; event_name: string; payload: Record<string, unknown> };

export type LockResult = { ok: true; picks: StoredPick[] } | { ok: false; reason: "locked" | "already" };
export type ClaimResult = { ok: true; player: Player } | { ok: false; reason: "handle_taken" | "email_taken" | "claimed" };

/** Persistence only. Game rules live in service.ts and game.ts. */
export interface Store {
  mode: "demo" | "live";
  /** Clock used for lock checks. */
  now(): Date;
  /** Calendar date whose ISO week the leaderboard shows. */
  today(): string;

  getPlayer(id: string): Promise<Player | null>;
  ensurePlayer(id: string): Promise<Player>;
  /** One-time: an already claimed player can't be overwritten. */
  claim(id: string, handle: string, email: string | null): Promise<ClaimResult>;

  latestSlate(): Promise<Slate | null>;
  getSlate(id: number): Promise<Slate | null>;
  latestSettled(): Promise<SettledSlate | null>;
  settledOn(sessionDate: string): Promise<SettledSlate | null>;

  getPicks(playerId: string, slateId: number): Promise<StoredPick[]>;
  hasPicks(playerId: string): Promise<boolean>;
  /** All picks and the event in one transaction, re-checking the lock inside it. */
  lockPicks(playerId: string, slateId: number, picks: PickInput[], event: EventRow): Promise<LockResult>;

  /** Oldest first. */
  equity(playerId: string): Promise<EquityRow[]>;
  streak(playerId: string): Promise<StreakState>;
  /** Players with at least one played session in the week. `start` is equity before the week. */
  /** Whether every slate from `from` up to (excluding) `until` has settled. */
  allSettled(from: string, until: string): Promise<boolean>;
  weekEntries(seasonWeek: string, monday: string, viewer?: string): Promise<WeekEntry[]>;

  addEvent(event: EventRow): Promise<void>;
}
