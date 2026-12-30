# Hosted game Phase 4 — Postgres + nightly publisher + Next.js app

## Scope

Ship the hosted daily game end-to-end: Neon Postgres schema, a GitHub Actions nightly
publisher that reuses `desk/`, and a Vercel-ready Next.js app with Day-0 anonymous play,
sizing, practice blitz, scoreboard, share card, and event tracking.

| Piece | Location | Notes |
|---|---|---|
| Schema | `db/hosted_schema.sql` | Idempotent Postgres DDL for slates, picks, settlements, equity, streaks, events |
| Nightly publisher | `scripts/hosted_nightly.py` | Settle → refresh → select 5 → analyze → publish; `--dry-run` offline |
| Nightly Actions | `.github/workflows/hosted-nightly.yml` | Weekday after close; secrets: `DATABASE_URL`, `ANTHROPIC_API_KEY` |
| Hosted web app | `web/` | App Router + TypeScript + Tailwind; in-memory demo when `DATABASE_URL` unset |
| Deploy notes | `docs/development/hosted-game-deploy.md` | Exact Vercel / Neon / Actions env vars |

## Hard rules

- Starting balance **$10,000** (default 20% = $2,000/pick).
- User-facing copy always says **S&P 500** — zero `"SPY"` strings in rendered HTML or share text.
- Footer / share / rules: `"Paper-trading experiment with simulated money. Not investment advice."`
- No employer/company internals anywhere.
- Local Streamlit desk and all existing Python tests stay green.

## Nightly behavior

1. Resolve the NYSE session to publish (last completed session after close).
2. Settle the prior published slate first (idempotent per `slate_id` + ticker).
3. Refresh universe / prices via existing `desk/` helpers when not dry-run.
4. Select exactly 5 cards with `desk.slate.select_slate`. If fewer than 5 valid companies remain,
   publish **no** slate and exit cleanly.
5. Analyze each card with `analyze_hosted_card` and `STOCK_DESK_CLAUDE_RUNNER=api`.
6. Publish atomically (`session_date UNIQUE`).

`--dry-run` skips live Postgres and Anthropic; unit tests cover dry-run, idempotent settlement,
and `<5` refusal.

## Web app behavior

- Landing opens with **"Are you smarter than the S&P 500?"** and yesterday's settled verdict
  (when available), then today's 5 cards.
- Anonymous `player_id` cookie on first visit; optional handle/email claim after lock.
- Allocation 0–50% in 5% steps, default 20%, total ≤100%, remainder tracks S&P 500.
  Server rejects invalid payloads after `locks_at`.
- 60-second historical practice blitz is separate from the live $10,000 balance.
- You / Claude / S&P 500 scoreboard + ISO-week leaderboard.
- One-click X share intent URL + copy button.
- `POST /api/events` for 30-day funnel review; basic rate limits on picks and claim.

## Acceptance

- `make check` and `make ci` green (738+ Python tests, 0 pyright errors).
- `cd web && npm test` and `cd web && npm run build` green.
- Live smoke of `/`, `/api/today`, `/api/picks`, `/api/practice`, `/api/leaderboard`,
  `/api/events` with invalid-allocation rejection and zero `"SPY"` in HTML.
