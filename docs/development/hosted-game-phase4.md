# Hosted game Phase 4 — Postgres + nightly publisher + Next.js app

## Scope

Ship the hosted daily game end-to-end: Neon Postgres schema, a GitHub Actions nightly
publisher that reuses `desk/`, and a Vercel-ready Next.js app with Day-0 anonymous play,
sizing, practice blitz, scoreboard, share card, and event tracking.

| Piece | Location | Notes |
|---|---|---|
| Schema | `db/hosted_schema.sql` | Idempotent Postgres DDL for slates, picks, settlements, equity, streaks, events |
| Storage and market data | `desk/hosted_store.py`, `desk/hosted_market.py` | Postgres/memory store; live prices and profiles for a fresh runner |
| Nightly publisher | `scripts/hosted_nightly.py` | Settle → refresh → select 5 → analyze → publish; `--dry-run` offline |
| Nightly Actions | `.github/workflows/hosted-nightly.yml` | After the close, with a pre-open retry |
| Hosted web app | `web/` | App Router + TypeScript + Tailwind; in-memory demo when `DATABASE_URL` unset |
| Deploy notes | `docs/development/hosted-game-deploy.md` | Exact Vercel / Neon / Actions env vars |

## Hard rules

- Starting balance **$10,000** (default 20% = $2,000/pick).
- User-facing copy always says **S&P 500** — zero `"SPY"` strings in rendered HTML or share text.
- Footer / share / rules: `"Paper-trading experiment with simulated money. Not investment advice."`
- No employer/company internals anywhere.
- Local Streamlit desk and all existing Python tests stay green.

## Nightly behavior

1. The slate is for the next NYSE session. Picks lock at its open, and nothing is published once it has opened.
2. Settle every slate whose exit open has passed, oldest first, with `desk.hosted_game`. One transaction per slate
   writes returns, equity, and streaks, so retries change nothing. Players who skipped get `missed_day`.
   A missing price defers that slate and later ones; publishing continues and the run exits 1.
3. Refresh profiles (cached in `universe_companies`, up to 150 lookups a night) and prices into a scratch database.
4. Select five cards with `desk.slate.select_slate`. With fewer than five valid companies, publish nothing and exit cleanly.
   Screener scores come from `signals.anomaly_flags`. No catalyst feed is wired, so those slots fall back to other buckets.
5. Analyze each card with `analyze_hosted_card` and `STOCK_DESK_CLAUDE_RUNNER=api`. An answer that fails grounding becomes Hold.
6. Publish atomically (`session_date UNIQUE`).

`--dry-run` runs the same pipeline on synthetic data in memory.

## Web app behavior

- `web/src/lib/db.ts` picks Postgres or the in-memory preview. Rules live in `service.ts` and `game.ts`.
  Live balances come only from the Python job. The TypeScript math is for per-pick attribution and the preview,
  and `web/tests/fixtures/parity.json` is checked from both test suites.
- Landing opens with "Your stock picks probably lose to the S&P 500.", then the player's last settled result (or Claude's result for new visitors), then today's cards.
- Visitors get an anonymous cookie. The stored player id is a hash of its token. A handle can be claimed once, after locking picks.
- Stakes run 0–50% in 5% steps, default 20%, total at most 100%. Picks are final once submitted.
  Unpicked cards and any remainder track the S&P 500.
- A pick beats Claude when the player's call is right and Claude's isn't.
- The 60-second practice round uses 20 bundled historical sessions and never touches live balances.
- The weekly leaderboard rebases everyone to $10,000 each Monday and ranks by gain over the S&P 500.
  Friday's session settles on Monday evening, so last week's standings stay on the scoreboard.
- X share link and copy button, event tracking, and per-player and per-IP rate limits.

## Acceptance

- `make check` and `make ci` green (738+ Python tests, 0 pyright errors).
- `cd web && npm test` and `cd web && npm run build` green.
- Live smoke of `/`, `/api/today`, `/api/picks`, `/api/practice`, `/api/leaderboard`,
  `/api/events` with invalid-allocation rejection and zero `"SPY"` in HTML.
