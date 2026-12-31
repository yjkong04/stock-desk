# Hosted game: deployment and secrets

Vercel serves the Next.js app in `web/`, Neon Postgres holds game data, and GitHub Actions runs the nightly job.

## Environment variables

| Name | Where | Required | Purpose |
|---|---|---|---|
| `DATABASE_URL` | Vercel env var and GitHub Actions secret | Yes | Neon Postgres connection string. Use the pooled URL on Vercel. |
| `XAI_API_KEY` | GitHub Actions secret | Yes | Grok's call on each card (xAI chat completions) |
| `STOCK_DESK_CLAUDE_RUNNER=xai` | Set in `.github/workflows/hosted-nightly.yml` | Yes | Makes the job use the xAI / Grok API. Nothing to add by hand. |
| `STOCK_DESK_XAI_MODEL` | Optional env override | No | Defaults to `grok-4-fast-reasoning`. Override only when xAI renames models. |
| `SEC_USER_AGENT` | GitHub Actions secret | Yes | `Your Name you@example.com`, used to look up SEC issuer IDs |
| `FINNHUB_API_KEY` | GitHub Actions secret | Recommended | Company news. Without it Grok sees only SEC filings, and more cards come back as Hold. |

Vercel needs only `DATABASE_URL`. Keep secrets out of git.

## One-time setup

1. **Neon:** create a project and apply the schema: `psql "$DATABASE_URL" -f db/hosted_schema.sql`.
   The file is safe to re-run, and the nightly job applies it on every run.
2. **GitHub Actions:** add the secrets in Settings → Secrets and variables → Actions.
   Run the "Hosted nightly" workflow by hand after a market close to publish the first slate.
3. **Vercel:** import the repo, set Root Directory to `web`, add `DATABASE_URL`, and deploy.

## Schedule

- 23:00 UTC Monday–Friday: settle finished slates, then publish the slate for the next session.
- 11:00 UTC Tuesday–Saturday: retry. It does nothing if the evening run succeeded.
- Scheduled runs skip themselves while `DATABASE_URL` is unset. A manual run during market hours settles but doesn't publish.

## When the job fails

- **Exit 2:** a required variable is missing. The log names it.
- **`Settlement of … deferred`:** an opening price is missing. Tonight's slate was still published and the next run retries.
  Later slates wait behind it because balances compound. If a company was delisted and the price will never arrive,
  that needs a manual decision about how to settle it.
- **`MarketDataError`:** the price provider returned nothing. The morning run retries.
- **`ClaudeError`:** the xAI / Grok API failed. No partial slate is published.

## Checks after deploy

- `/` shows "Your stock picks probably lose to the S&P 500." and the disclaimer.
- `/api/today`, `/api/leaderboard`, and `/api/practice` return 200. `/api/today` reports `"mode": "live"`.
- `POST /api/picks` with a 55% stake returns 400.

## Local preview and tests

```bash
uv run python scripts/hosted_nightly.py --dry-run   # offline, synthetic data
cd web && npm ci && npm test && npm run build && npm start
```

Without `DATABASE_URL` the app runs an in-memory preview on real historical prices with sample calls.
Use "Preview as a returning player" in the banner to see a settled result and the share card.
Don't leave a public Vercel deployment without `DATABASE_URL`: preview data vanishes and differs between instances.

To also run the Postgres tests, point `HOSTED_TEST_DATABASE_URL` at a throwaway database. **They truncate the game tables.**

## 30-day review

Events land in the `events` table. `picks_locked` and `handle_claimed` are written by the server;
rows sent by browsers carry `"source": "client"` in `payload_json`.

```sql
SELECT event_name, COUNT(*), COUNT(DISTINCT player_id) FROM events
WHERE created_at > NOW() - INTERVAL '30 days' GROUP BY 1 ORDER BY 2 DESC;

SELECT payload_json->>'changed_defaults' AS changed, COUNT(*) FROM events
WHERE event_name = 'picks_locked' AND payload_json->>'source' IS NULL GROUP BY 1;
```

## Known limits

- A player is identified by a browser cookie. Claiming a handle saves it to that player, but there is no sign-in
  to recover the account on another device or after clearing cookies. Emails aren't verified.
- Rate limits are counted per server instance.
