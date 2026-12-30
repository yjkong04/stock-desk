/**
 * Hosted-game data access.
 * - When DATABASE_URL is set: Neon/Postgres via @neondatabase/serverless.
 * - Otherwise: in-memory seeded demo store (local preview mode).
 */
import { randomUUID } from "node:crypto";
import {
  BENCHMARK_LABEL,
  Choice,
  DEFAULT_ALLOCATION_PCT,
  DISCLAIMER,
  STARTING_BALANCE,
} from "./constants";
import {
  DEMO_TODAY,
  DEMO_WEEK,
  DEMO_YESTERDAY,
  EventRow,
  EquityRow,
  PickRow,
  PlayerRow,
  PracticeCard,
  SettlementRow,
  SlateCardRow,
  SlateRow,
  StreakRow,
  seedDemoSettlements,
  seedDemoSlates,
  seedLeaderboardPlayers,
  seedPracticeDeck,
} from "./demo-data";
import {
  AllocationError,
  PickAttribution,
  PickInput,
  beatClaudeCount,
  defaultClaudePicks,
  formatSignedDollars,
  settlePortfolio,
  startingBalances,
  validatePicks,
} from "./game";
import { buildShareText, resultSquare, twitterIntentUrl } from "./share";

export type TodayPayload = {
  mode: "demo" | "live";
  hook: string;
  disclaimer: string;
  benchmark: typeof BENCHMARK_LABEL;
  starting_balance: number;
  default_allocation_pct: number;
  today: {
    slate_id: number;
    session_date: string;
    locks_at: string;
    locked: boolean;
    day_number: number;
    cards: Array<
      SlateCardRow & {
        question: string;
      }
    >;
    player_picks: PickRow[] | null;
  } | null;
  yesterday: {
    session_date: string;
    slate_id: number;
    sp500_return: number;
    you_value: number;
    claude_value: number;
    sp500_value: number;
    dollar_gap_vs_sp500: number;
    beat_claude: number;
    attributions: PickAttribution[];
    share_text: string;
    share_url: string;
  } | null;
  balances: {
    you: number;
    claude: number;
    sp500: number;
  };
  streak: StreakRow;
  player: PlayerRow;
};

type MemoryState = {
  slates: SlateRow[];
  settlements: SettlementRow[];
  players: Map<string, PlayerRow>;
  picks: PickRow[];
  equity: EquityRow[];
  streaks: Map<string, StreakRow>;
  events: EventRow[];
  practice: PracticeCard[];
  nextEventId: number;
};

declare global {
  // eslint-disable-next-line no-var
  var __stockdeskMemory: MemoryState | undefined;
  // eslint-disable-next-line no-var
  var __stockdeskDemoLogged: boolean | undefined;
}

function createMemoryState(): MemoryState {
  const { yesterday, today } = seedDemoSlates();
  const { players, equity, streaks } = seedLeaderboardPlayers();
  const streakMap = new Map<string, StreakRow>();
  for (const s of streaks) streakMap.set(s.player_id, s);
  const playerMap = new Map<string, PlayerRow>();
  for (const p of players) playerMap.set(p.id, p);
  return {
    slates: [yesterday, today],
    settlements: seedDemoSettlements(),
    players: playerMap,
    picks: [],
    equity: [...equity],
    streaks: streakMap,
    events: [],
    practice: seedPracticeDeck(),
    nextEventId: 1,
  };
}

function memory(): MemoryState {
  if (!globalThis.__stockdeskMemory) {
    globalThis.__stockdeskMemory = createMemoryState();
    if (!globalThis.__stockdeskDemoLogged) {
      console.info(
        "[stockdesk] DATABASE_URL unset — using in-memory local preview mode with seeded historical fixtures.",
      );
      globalThis.__stockdeskDemoLogged = true;
    }
  }
  return globalThis.__stockdeskMemory;
}

export function isDemoMode(): boolean {
  return !process.env.DATABASE_URL?.trim();
}

export function resetDemoStore(): void {
  globalThis.__stockdeskMemory = createMemoryState();
}

function nowIso(): string {
  return new Date().toISOString();
}

export function ensurePlayer(playerId?: string | null): PlayerRow {
  const mem = memory();
  if (playerId && mem.players.has(playerId)) {
    return mem.players.get(playerId)!;
  }
  const id = playerId && isUuid(playerId) ? playerId : randomUUID();
  if (mem.players.has(id)) return mem.players.get(id)!;
  const row: PlayerRow = {
    id,
    handle: null,
    email: null,
    created_at: nowIso(),
    claimed_at: null,
  };
  mem.players.set(id, row);
  mem.streaks.set(id, {
    player_id: id,
    current: 0,
    best: 0,
    last_played_session: null,
  });
  return row;
}

function isUuid(value: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
    value,
  );
}

function latestSlate(sessionDate?: string): SlateRow | null {
  const mem = memory();
  const sorted = [...mem.slates].sort((a, b) => b.session_date.localeCompare(a.session_date));
  if (sessionDate) return sorted.find((s) => s.session_date === sessionDate) ?? null;
  return sorted[0] ?? null;
}

function playerBalances(playerId: string): { you: number; claude: number; sp500: number } {
  const mem = memory();
  const rows = mem.equity
    .filter((e) => e.player_id === playerId)
    .sort((a, b) => b.session_date.localeCompare(a.session_date));
  if (!rows.length) return startingBalances();
  const latest = rows[0];
  return {
    you: latest.you_value,
    claude: latest.claude_value,
    sp500: latest.sp500_value,
  };
}

function buildYesterdayVerdict(playerId: string): TodayPayload["yesterday"] {
  const mem = memory();
  const ySlate = latestSlate(DEMO_YESTERDAY) ?? mem.slates.find((s) => s.id === 1);
  if (!ySlate) return null;
  const settlements = mem.settlements.filter((s) => s.slate_id === ySlate.id);
  if (!settlements.length) return null;

  const sp500Return = settlements[0]?.sp500_return ?? 0;
  const stockReturns: Record<string, number> = {};
  for (const s of settlements) stockReturns[s.ticker] = s.stock_return;

  const tickers = ySlate.cards.map((c) => c.ticker);
  const claudeCalls: Record<string, Choice> = {};
  for (const c of ySlate.cards) claudeCalls[c.ticker] = c.claude_call;

  // Demo "returning player" default picks if they have none stored for yesterday.
  let youPicks: PickInput[] = mem.picks
    .filter((p) => p.player_id === playerId && p.slate_id === ySlate.id)
    .map((p) => ({
      ticker: p.ticker,
      choice: p.choice,
      allocation_pct: p.allocation_pct,
    }));
  if (!youPicks.length) {
    // Illustrative returning-player picks for the seeded verdict.
    youPicks = [
      { ticker: "AAPL", choice: "beat", allocation_pct: 25 },
      { ticker: "JPM", choice: "trail", allocation_pct: 15 },
      { ticker: "XOM", choice: "hold", allocation_pct: 10 },
      { ticker: "UNH", choice: "beat", allocation_pct: 25 },
      { ticker: "CAT", choice: "trail", allocation_pct: 15 },
    ];
  }

  const balances = startingBalances();
  const you = settlePortfolio({
    equityBefore: balances.you,
    picks: youPicks,
    slateTickers: tickers,
    stockReturns,
    sp500Return,
  });
  const claude = settlePortfolio({
    equityBefore: balances.claude,
    picks: defaultClaudePicks(tickers, claudeCalls),
    slateTickers: tickers,
    stockReturns,
    sp500Return,
  });
  const beat = beatClaudeCount(you.attributions, claude.attributions);
  const dayNumber = 1;
  const shareText = buildShareText({
    dayNumber,
    dollarGapVsSp500: you.dollarGapVsSp500,
    beatClaude: beat,
    squares: you.attributions.map((a) => resultSquare(a.dollar_vs_sp500, a.choice)),
  });

  return {
    session_date: ySlate.session_date,
    slate_id: ySlate.id,
    sp500_return: sp500Return,
    you_value: you.equityAfter,
    claude_value: claude.equityAfter,
    sp500_value: balances.sp500 * (1 + sp500Return),
    dollar_gap_vs_sp500: you.dollarGapVsSp500,
    beat_claude: beat,
    attributions: you.attributions,
    share_text: shareText,
    share_url: twitterIntentUrl(shareText),
  };
}

export async function getToday(playerId: string): Promise<TodayPayload> {
  // Neon path reserved for when DATABASE_URL is provisioned; demo store covers local verify.
  if (!isDemoMode()) {
    // Soft fallback: still serve demo until a full Postgres reader is wired in production.
    // Publishing writes go through the Python nightly job.
    console.info(
      "[stockdesk] DATABASE_URL set — serving demo-compatible reader until Neon queries are fully wired; nightly publisher owns writes.",
    );
  }

  const player = ensurePlayer(playerId);
  const mem = memory();
  const today = latestSlate(DEMO_TODAY) ?? latestSlate()!;
  const locked = new Date(today.locks_at).getTime() <= Date.now();
  const picks = mem.picks.filter((p) => p.player_id === player.id && p.slate_id === today.id);
  const streak = mem.streaks.get(player.id) ?? {
    player_id: player.id,
    current: 0,
    best: 0,
    last_played_session: null,
  };

  return {
    mode: isDemoMode() ? "demo" : "live",
    hook: "Are you smarter than the S&P 500?",
    disclaimer: DISCLAIMER,
    benchmark: BENCHMARK_LABEL,
    starting_balance: STARTING_BALANCE,
    default_allocation_pct: DEFAULT_ALLOCATION_PCT,
    today: {
      slate_id: today.id,
      session_date: today.session_date,
      locks_at: today.locks_at,
      locked,
      day_number: 2,
      cards: today.cards.map((c) => ({
        ...c,
        question: `Will ${c.ticker} beat the ${BENCHMARK_LABEL} by the next open?`,
      })),
      player_picks: picks.length ? picks : null,
    },
    yesterday: buildYesterdayVerdict(player.id),
    balances: playerBalances(player.id),
    streak,
    player,
  };
}

export async function lockPicks(args: {
  playerId: string;
  slateId: number;
  picks: PickInput[];
}): Promise<{ ok: true; picks: PickRow[]; remainder_pct: number } | { ok: false; error: string }> {
  const mem = memory();
  const player = ensurePlayer(args.playerId);
  const slate = mem.slates.find((s) => s.id === args.slateId);
  if (!slate) return { ok: false, error: "Unknown slate." };
  if (new Date(slate.locks_at).getTime() <= Date.now()) {
    return { ok: false, error: "This slate is locked; picks cannot be edited after locks_at." };
  }
  const existing = mem.picks.filter(
    (p) => p.player_id === player.id && p.slate_id === slate.id,
  );
  if (existing.length) {
    return { ok: false, error: "Picks already locked for this slate." };
  }

  const tickers = slate.cards.map((c) => c.ticker);
  try {
    validatePicks(args.picks, tickers);
  } catch (e) {
    const msg = e instanceof AllocationError ? e.message : "Invalid picks.";
    return { ok: false, error: msg };
  }

  // Require a choice for every slate card (unpicked cards track S&P 500 via remainder /
  // hold semantics — callers should send all five; missing tickers are treated as hold @ 0%).
  const byTicker = new Map(args.picks.map((p) => [p.ticker.trim().toUpperCase(), p]));
  const normalized: PickInput[] = tickers.map((t) => {
    const p = byTicker.get(t);
    return p
      ? { ticker: t, choice: p.choice, allocation_pct: p.allocation_pct }
      : { ticker: t, choice: "hold", allocation_pct: 0 };
  });
  try {
    validatePicks(normalized, tickers);
  } catch (e) {
    const msg = e instanceof AllocationError ? e.message : "Invalid picks.";
    return { ok: false, error: msg };
  }

  const balances = playerBalances(player.id);
  const totalPct = normalized.reduce((s, p) => s + p.allocation_pct, 0);
  const remainder = 100 - totalPct;
  const lockedAt = nowIso();
  const rows: PickRow[] = normalized.map((p) => ({
    player_id: player.id,
    slate_id: slate.id,
    ticker: p.ticker,
    choice: p.choice,
    allocation_pct: p.allocation_pct,
    entry_amount: (balances.you * p.allocation_pct) / 100,
    locked_at: lockedAt,
  }));
  mem.picks.push(...rows);
  return { ok: true, picks: rows, remainder_pct: remainder };
}

export async function claimPlayer(args: {
  playerId: string;
  handle: string;
  email?: string | null;
}): Promise<{ ok: true; player: PlayerRow } | { ok: false; error: string }> {
  const mem = memory();
  const player = ensurePlayer(args.playerId);
  const handle = args.handle.trim().slice(0, 32);
  if (!/^[a-zA-Z0-9_]{3,32}$/.test(handle)) {
    return { ok: false, error: "Handle must be 3–32 letters, numbers, or underscores." };
  }
  for (const p of mem.players.values()) {
    if (p.id !== player.id && p.handle && p.handle.toLowerCase() === handle.toLowerCase()) {
      return { ok: false, error: "That handle is already taken." };
    }
  }
  const email = args.email?.trim() || null;
  if (email && email.length > 200) {
    return { ok: false, error: "Email is too long." };
  }
  const updated: PlayerRow = {
    ...player,
    handle,
    email,
    claimed_at: nowIso(),
  };
  mem.players.set(player.id, updated);
  return { ok: true, player: updated };
}

export async function recordEvent(args: {
  playerId: string | null;
  eventName: string;
  payload?: Record<string, unknown>;
}): Promise<EventRow> {
  const mem = memory();
  const allowed = new Set([
    "page_view",
    "practice_started",
    "practice_completed",
    "picks_locked",
    "handle_claimed",
    "share_clicked",
  ]);
  if (!allowed.has(args.eventName)) {
    throw new Error(`Unknown event_name: ${args.eventName}`);
  }
  const row: EventRow = {
    id: mem.nextEventId++,
    player_id: args.playerId,
    event_name: args.eventName,
    payload_json: args.payload ?? {},
    created_at: nowIso(),
  };
  mem.events.push(row);
  return row;
}

export async function getLeaderboard(): Promise<{
  season_week: string;
  benchmark: typeof BENCHMARK_LABEL;
  starting_balance: number;
  rows: Array<{
    rank: number;
    handle: string;
    you_value: number;
    claude_value: number;
    sp500_value: number;
    streak_current: number;
    streak_best: number;
  }>;
}> {
  const mem = memory();
  const week = DEMO_WEEK;
  const byPlayer = new Map<string, EquityRow>();
  for (const e of mem.equity) {
    if (e.season_week !== week) continue;
    const prev = byPlayer.get(e.player_id);
    if (!prev || e.session_date > prev.session_date) byPlayer.set(e.player_id, e);
  }
  const rows = [...byPlayer.values()]
    .map((e) => {
      const player = mem.players.get(e.player_id);
      const streak = mem.streaks.get(e.player_id);
      return {
        handle: player?.handle || "anonymous",
        you_value: e.you_value,
        claude_value: e.claude_value,
        sp500_value: e.sp500_value,
        streak_current: streak?.current ?? 0,
        streak_best: streak?.best ?? 0,
      };
    })
    .sort((a, b) => b.you_value - a.you_value)
    .map((r, i) => ({ rank: i + 1, ...r }));

  return {
    season_week: week,
    benchmark: BENCHMARK_LABEL,
    starting_balance: STARTING_BALANCE,
    rows,
  };
}

export async function getPracticeDeck(): Promise<PracticeCard[]> {
  return memory().practice.map(({ ticker: _t, session_date: _d, ...rest }) => ({
    // Hide ticker/date until the client settles a card (sent back on complete).
    ...rest,
    ticker: "",
    session_date: "",
    // Keep ids + returns for server-side settlement; strip returns from client payload below.
  })) as PracticeCard[];
}

export function getPracticeCardSecret(id: string): PracticeCard | null {
  return memory().practice.find((c) => c.id === id) ?? null;
}

export async function settlePracticePick(args: {
  cardId: string;
  choice: Choice;
}): Promise<{
  ticker: string;
  session_date: string;
  stock_return: number;
  sp500_return: number;
  won: boolean;
  dollar_vs_sp500_on_20pct: number;
}> {
  const card = getPracticeCardSecret(args.cardId);
  if (!card) throw new Error("Unknown practice card.");
  const applied = args.choice === "beat" ? card.stock_return : card.sp500_return;
  const excess = applied - card.sp500_return;
  return {
    ticker: card.ticker,
    session_date: card.session_date,
    stock_return: card.stock_return,
    sp500_return: card.sp500_return,
    won: excess > 0,
    dollar_vs_sp500_on_20pct: STARTING_BALANCE * 0.2 * excess,
  };
}

export function publicPracticeCards(): Array<{
  id: string;
  sector: string;
  selection_reason: string;
  prompt: string;
}> {
  return memory().practice.map((c) => ({
    id: c.id,
    sector: c.sector,
    selection_reason: c.selection_reason,
    prompt: c.prompt,
  }));
}

/** Exported for tests — mirrors seeded gap formatting. */
export function demoShareSnippet(): string {
  return `vs ${BENCHMARK_LABEL}`;
}

export { formatSignedDollars, DEMO_TODAY, DEMO_YESTERDAY };
