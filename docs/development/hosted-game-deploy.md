# Hosted game — deployment & secrets

Concise checklist for Vercel (Next.js `web/`) + Neon Postgres + GitHub Actions nightly.

## Environment variables

| Name | Where | Purpose |
|---|---|---|
| `DATABASE_URL` | Vercel **and** GitHub Actions secret | Neon Postgres connection string (publisher writes; app reads) |
| `ANTHROPIC_API_KEY` | GitHub Actions secret (nightly) | Messages API for `analyze_hosted_card` |
| `STOCK_DESK_CLAUDE_RUNNER` | GitHub Actions env (set to `api` in the workflow) | Force API runner on the publisher |
| `FINNHUB_API_KEY` | GitHub Actions secret | News bundle for hosted cards |
| `FRED_API_KEY` | GitHub Actions secret | Optional macro context in bundles |
| `SEC_USER_AGENT` | GitHub Actions secret | SEC identification string (`Name email@…`) |

Local Streamlit desk keeps using `.env` as today. Do **not** commit secrets.

## One-time setup

1. **Neon:** create a project, copy the pooled `DATABASE_URL`, apply `db/hosted_schema.sql` (the nightly workflow also applies it idempotently).
2. **GitHub Actions:** add the secrets above. Workflow: `.github/workflows/hosted-nightly.yml` (weekday after the cash close; supports `workflow_dispatch` + dry-run).
3. **Vercel:** import the repo, set Root Directory to `web`, add `DATABASE_URL`, deploy. Until `DATABASE_URL` is set, the app runs in **local preview mode** with seeded fixtures (logged once on the server).
4. Confirm `STOCK_DESK_CLAUDE_RUNNER=api` only on the hosted nightly job — local desk defaults to `cli`.

## Smoke checks after deploy

- `GET /` shows “Are you smarter than the S&P 500?” and the disclaimer in the footer.
- `GET /api/today`, `/api/leaderboard`, `/api/practice` return 200.
- `POST /api/picks` rejects totals `>100%`, per-name `>50%`, and non-5% steps.
- Rendered HTML contains **zero** user-facing `"SPY"` strings (benchmark is always **S&P 500**).
- Starting balance is **$10,000** (default 20% = $2,000/pick).

## Local preview (no Neon)

```bash
cd web
npm install
npm test
npm run build
npm run start
```

With `DATABASE_URL` unset, `web/src/lib/db.ts` serves the in-memory seeded store.
