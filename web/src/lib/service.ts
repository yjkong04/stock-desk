/** Game use cases shared by pages and API routes. */
import { BENCHMARK_LABEL, Choice, DEFAULT_ALLOCATION_PCT, DISCLAIMER, HOOK, SLATE_SIZE, STARTING_BALANCE } from "./constants";
import { AllocationError, Balances, beatsClaude, defaultClaudePicks, isoSeasonWeek, PickInput, previousWeekStart, settlePortfolio, startingBalances, validatePicks, weekStart } from "./game";
import { buildShareText, resultSquare, twitterIntentUrl } from "./share";
import type { EquityRow, SettledSlate, SlateCard, Store, WeekEntry } from "./store";

export class GameError extends Error {
  constructor(message: string, readonly status = 400) {
    super(message);
  }
}

/** Defense in depth for model-written text. */
const TICKER = "(?<![A-Za-z])\\$?S[P]Y(?![A-Za-z])";
export const clean = (s: string) => s.replace(new RegExp(TICKER, "g"), BENCHMARK_LABEL);
const namesTicker = (s: string) => new RegExp(TICKER, "i").test(s);

function publicCard(c: SlateCard) {
  return {
    ...c,
    name: clean(c.name),
    selection_reason: clean(c.selection_reason),
    thesis: clean(c.thesis),
    invalidation: clean(c.invalidation),
    evidence: c.evidence
      .filter((e) => /^https?:\/\//i.test(e.url) && !namesTicker(e.url))
      .map((e) => ({ url: e.url, claim: clean(e.claim) })),
    risks: (c.risks ?? []).map(clean),
    question: `Will ${c.ticker} beat the ${BENCHMARK_LABEL} by the next open?`,
  };
}

const balancesOf = (r?: Balances): Balances => (r ? { you: r.you, claude: r.claude, sp500: r.sp500 } : startingBalances());

function settleSlate(slate: SettledSlate, picks: PickInput[], equityBefore: number) {
  return settlePortfolio({
    equityBefore,
    picks,
    slateTickers: slate.cards.map((c) => c.ticker),
    stockReturns: slate.returns,
    sp500Return: slate.sp500_return,
  });
}

function claudeOn(slate: SettledSlate, equityBefore: number) {
  const calls = Object.fromEntries(slate.cards.map((c) => [c.ticker, c.claude_call])) as Record<string, Choice>;
  return settleSlate(slate, defaultClaudePicks(Object.keys(calls), calls), equityBefore);
}

async function buildVerdict(store: Store, playerId: string, history: EquityRow[]) {
  const i = history.findLastIndex((r) => r.played);
  if (i < 0) return null;
  const row = history[i];
  const slate = await store.settledOn(row.session_date);
  if (!slate) return null;
  const before = balancesOf(history[i - 1]);
  const picks = (await store.getPicks(playerId, slate.id)).map(({ ticker, choice, allocation_pct }) => ({ ticker, choice, allocation_pct }));
  const you = settleSlate(slate, picks, before.you);
  const claude = claudeOn(slate, before.claude);
  const attributions = slate.cards.map((c) => {
    const a = you.attributions.find((x) => x.ticker === c.ticker);
    const choice: Choice = a?.choice ?? "hold";
    const stock = slate.returns[c.ticker];
    return {
      ticker: c.ticker,
      name: clean(c.name),
      choice,
      allocation_pct: a?.allocation_pct ?? 0,
      claude_call: c.claude_call,
      stock_return: stock,
      dollar_vs_sp500: a?.dollar_vs_sp500 ?? 0,
      beat_claude: beatsClaude(choice, c.claude_call, stock, slate.sp500_return),
      square: resultSquare(choice, stock, slate.sp500_return),
    };
  });
  const beat = attributions.filter((a) => a.beat_claude).length;
  const shareText = buildShareText({
    dayNumber: slate.number,
    dollarGapVsSp500: you.dollarGapVsSp500,
    beatClaude: beat,
    squares: attributions.map((a) => a.square),
  });
  return {
    session_date: slate.session_date,
    day_number: slate.number,
    sp500_return: slate.sp500_return,
    balances: balancesOf(row),
    dollar_gap_vs_sp500: you.dollarGapVsSp500,
    claude_gap_vs_sp500: claude.dollarGapVsSp500,
    remainder_pct: you.remainderPct,
    beat_claude: beat,
    attributions,
    share_text: shareText,
    share_url: twitterIntentUrl(shareText),
  };
}

async function buildRecap(store: Store) {
  const slate = await store.latestSettled();
  if (!slate) return null;
  return {
    session_date: slate.session_date,
    day_number: slate.number,
    sp500_return: slate.sp500_return,
    claude_gap_vs_sp500: claudeOn(slate, STARTING_BALANCE).dollarGapVsSp500,
    cards: slate.cards.map((c) => ({
      ticker: c.ticker,
      name: clean(c.name),
      claude_call: c.claude_call,
      stock_return: slate.returns[c.ticker],
    })),
  };
}

export async function getToday(store: Store, playerId: string) {
  const [player, slate, history, streak, hasPicks] = await Promise.all([
    store.getPlayer(playerId),
    store.latestSlate(),
    store.equity(playerId),
    store.streak(playerId),
    store.hasPicks(playerId),
  ]);
  const picks = slate ? await store.getPicks(playerId, slate.id) : [];
  const verdict = await buildVerdict(store, playerId, history);
  return {
    mode: store.mode,
    hook: HOOK,
    disclaimer: DISCLAIMER,
    benchmark: BENCHMARK_LABEL,
    starting_balance: STARTING_BALANCE,
    default_allocation_pct: DEFAULT_ALLOCATION_PCT,
    player: { handle: player?.handle ?? null, claimed: Boolean(player?.claimed_at), has_played: hasPicks },
    balances: balancesOf(history.at(-1)),
    streak,
    yesterday: verdict,
    recap: verdict ? null : await buildRecap(store),
    today: slate && {
      slate_id: slate.id,
      day_number: slate.number,
      session_date: slate.session_date,
      locks_at: slate.locks_at,
      locked: new Date(slate.locks_at) <= store.now(),
      cards: slate.cards.map(publicCard),
      player_picks: picks.length ? picks : null,
    },
  };
}
export type TodayPayload = Awaited<ReturnType<typeof getToday>>;

const LOCKED = "This slate is locked. Picks can't be changed after the open.";
const ALREADY = "Your picks for this slate are already locked.";

function parsePicks(raw: unknown): PickInput[] {
  if (!Array.isArray(raw) || raw.length === 0) throw new GameError("Choose Beat or Trail on at least one card.");
  if (raw.length > SLATE_SIZE) throw new GameError(`A slate has at most ${SLATE_SIZE} picks.`);
  return raw.map((p) => {
    if (!p || typeof p !== "object" || typeof p.ticker !== "string") throw new GameError("Each pick needs a ticker.");
    return {
      ticker: p.ticker.trim().toUpperCase(),
      choice: p.choice,
      allocation_pct: p.allocation_pct === undefined ? DEFAULT_ALLOCATION_PCT : p.allocation_pct,
    };
  });
}

export async function submitPicks(store: Store, playerId: string, body: Record<string, unknown>) {
  const picks = parsePicks(body.picks);
  const id = body.slate_id;
  if (id !== undefined && !(Number.isSafeInteger(id) && (id as number) > 0)) throw new GameError("Invalid slate_id.");
  const slate = id === undefined ? await store.latestSlate() : await store.getSlate(id as number);
  if (!slate) throw new GameError("That slate doesn't exist.", 404);
  try {
    validatePicks(picks, slate.cards.map((c) => c.ticker));
  } catch (e) {
    if (e instanceof AllocationError) throw new GameError(e.message);
    throw e;
  }
  if (new Date(slate.locks_at) <= store.now()) throw new GameError(LOCKED, 409);

  const sizes = picks.map((p) => p.allocation_pct);
  const remainder = 100 - sizes.reduce((a, b) => a + b, 0);
  const distribution: Record<string, number> = {};
  for (const s of sizes) distribution[s] = (distribution[s] ?? 0) + 1;
  const result = await store.lockPicks(playerId, slate.id, picks, {
    player_id: playerId,
    event_name: "picks_locked",
    payload: {
      slate_id: slate.id,
      session_date: slate.session_date,
      pick_count: picks.length,
      allocation_pcts: sizes,
      sizing_distribution: distribution,
      changed_defaults: sizes.some((s) => s !== DEFAULT_ALLOCATION_PCT),
      remainder_pct: remainder,
    },
  });
  if (!result.ok) throw new GameError(result.reason === "locked" ? LOCKED : ALREADY, 409);
  return {
    ok: true,
    picks: result.picks,
    remainder_pct: remainder,
    message: `Picks locked. ${remainder}% unallocated tracks the ${BENCHMARK_LABEL}.`,
  };
}

export async function claimPlayer(store: Store, playerId: string, body: Record<string, unknown>) {
  const handle = typeof body.handle === "string" ? body.handle.trim() : "";
  if (!/^[A-Za-z0-9_]{3,20}$/.test(handle)) throw new GameError("Handle must be 3–20 letters, numbers, or underscores.");
  if (body.email != null && typeof body.email !== "string") throw new GameError("Enter a valid email address.");
  const email = (typeof body.email === "string" && body.email.trim().toLowerCase()) || null;
  if (email && (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))) throw new GameError("Enter a valid email address.");
  if (!(await store.hasPicks(playerId))) throw new GameError("Lock your first picks before claiming a handle.", 409);
  await store.ensurePlayer(playerId);
  const result = await store.claim(playerId, handle, email);
  if (!result.ok) {
    const why = { handle_taken: "That handle is taken.", email_taken: "That email can't be used.", claimed: "This player already has a handle." };
    throw new GameError(why[result.reason], 409);
  }
  await store.addEvent({ player_id: playerId, event_name: "handle_claimed", payload: { with_email: Boolean(email) } });
  return { ok: true, player: { handle: result.player.handle, claimed: true } };
}

export const CLIENT_EVENTS = ["page_view", "practice_started", "practice_completed", "picks_locked", "handle_claimed", "share_clicked"];

const scalar = (v: unknown) =>
  typeof v === "boolean" || (typeof v === "number" && Number.isFinite(v)) || (typeof v === "string" && v.length <= 100 && !v.includes("\u0000"));

/** Keeps client telemetry small and flat: short scalars, or short lists of them. */
function eventPayload(raw: Record<string, unknown>): Record<string, unknown> {
  const entries = Object.entries(raw);
  if (entries.length > 12) throw new GameError("payload has too many fields.");
  for (const [k, v] of entries) {
    const ok = /^[a-z0-9_]{1,40}$/i.test(k) && (scalar(v) || (Array.isArray(v) && v.length <= 10 && v.every(scalar)));
    if (!ok) throw new GameError("payload values must be short text, numbers, booleans, or short lists of them.");
  }
  return Object.fromEntries(entries);
}

export async function trackEvent(store: Store, playerId: string, body: Record<string, unknown>) {
  const name = body.event_name;
  if (typeof name !== "string" || !CLIENT_EVENTS.includes(name)) throw new GameError("Unknown event_name.");
  const payload = body.payload ?? body.payload_json ?? {};
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) throw new GameError("payload must be an object.");
  const safe = eventPayload(payload as Record<string, unknown>);
  await store.ensurePlayer(playerId);
  await store.addEvent({ player_id: playerId, event_name: name, payload: { ...safe, source: "client" } });
  return { ok: true, event_name: name };
}

const rebase = (start: number, end: number) => STARTING_BALANCE * (end / start);

function rankWeek(entries: WeekEntry[], playerId: string) {
  return entries
    .map((e) => {
      const you = rebase(e.start.you, e.end.you);
      const sp500 = rebase(e.start.sp500, e.end.sp500);
      return {
        handle: e.handle ?? "Guest",
        is_you: e.player_id === playerId,
        week_value: you,
        week_claude: rebase(e.start.claude, e.end.claude),
        week_sp500: sp500,
        gap_vs_sp500: you - sp500,
        days_played: e.days_played,
        streak: e.streak,
      };
    })
    .sort((a, b) => b.gap_vs_sp500 - a.gap_vs_sp500 || a.handle.localeCompare(b.handle))
    .map((r, i) => ({ rank: i + 1, ...r }))
    .filter((r) => r.rank <= 50 || r.is_you);
}

export async function getLeaderboard(store: Store, playerId: string) {
  const today = store.today();
  const week = isoSeasonWeek(today);
  const monday = weekStart(today);
  // A week's last session settles in the following week, so last week's board stays available.
  const lastMonday = previousWeekStart(today);
  const lastWeek = isoSeasonWeek(lastMonday);
  const [entries, lastEntries, lastDone, history, streak] = await Promise.all([
    store.weekEntries(week, monday, playerId),
    store.weekEntries(lastWeek, lastMonday, playerId),
    store.allSettled(lastMonday, monday),
    store.equity(playerId),
    store.streak(playerId),
  ]);
  return {
    mode: store.mode,
    season_week: week,
    week_start: monday,
    benchmark: BENCHMARK_LABEL,
    starting_balance: STARTING_BALANCE,
    you: { balances: balancesOf(history.at(-1)), streak, history },
    rows: rankWeek(entries, playerId),
    previous_week: lastEntries.length
      ? { season_week: lastWeek, week_start: lastMonday, final: lastDone, rows: rankWeek(lastEntries, playerId) }
      : null,
  };
}
export type LeaderboardPayload = Awaited<ReturnType<typeof getLeaderboard>>;
