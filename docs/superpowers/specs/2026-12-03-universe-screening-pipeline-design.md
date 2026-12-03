# Design: Universe + Screening Data Pipeline (Phase 4, Sub-project A)

**Status**: Draft, pending user review.
**Scope**: Sub-project A only — the batch data pipeline that makes stock screening possible.
The screening *page* (filters, results table, UI) is Sub-project B and is explicitly out of
scope here; it will be designed and built against the interface this spec defines, after A
ships and is verified against real data.

## 1. Problem

`CLAUDE.md` §3A calls for a Stock Discovery tool that screens US equities by configurable
fundamental and quantitative criteria. Today's architecture can't support that: `nightly.py`,
`desk/db.py`'s schema, and every fetch module are scoped to the user's watchlist (capped at
`config.MAX_WATCHLIST = 25`). Screening a broader universe needs its own data — fundamentals,
market cap, and price-based signals for several hundred tickers the user has never added to
their watchlist — fetched, cached, and kept honest about staleness and missing data, without
fetching any of it live while a user is looking at a screen.

## 2. Goals

- Maintain a configurable, user-editable **candidate universe** (default: S&P 500 constituents)
  independent of the watchlist.
- Fetch and cache, per candidate ticker: EDGAR fundamentals/derived ratios (reusing
  `desk/valuation.py`), market cap, and price-based signals (reusing `desk/signals.py`) —
  without introducing any new financial calculation logic. This sub-project is plumbing, not new
  modeling.
- Respect two different natural refresh cadences for two different kinds of data (see §5).
- Never let one ticker's failure (bad CIK, no SEC coverage, yfinance hiccup) abort the run for
  everyone else — same discipline as `nightly.py`'s per-ticker `try/except`.
- Never silently fill a missing metric with 0 or an average (`CLAUDE.md` §4) — a metric that
  can't be computed for a candidate is simply absent from its cached row.
- Record `retrieved_at` and the fundamentals' true `period_end` separately, so staleness is
  always answerable, not just assumed.
- Be a good API citizen: real rate limiting with backoff on both EDGAR and yfinance, since
  neither publishes a safe limit this codebase currently relies on.

## 3. Non-goals (deferred to Sub-project B or later)

- The screening UI itself: filter widgets, results table, "add to watchlist" action.
- Sector-relative scoring reuse (`desk/scoring.py`) against the full candidate set — a natural
  fit later (500 candidates finally gives `compute_score` enough peers to avoid the
  absolute-threshold fallback most of the time), but that wiring belongs to Sub-project B, which
  consumes this pipeline's cached data.
- Expanding the universe beyond a single bundled list, or supporting multiple named universes.
- Automatically turning on the new scheduled jobs — per the existing `nightly` convention,
  this ships a script that *renders* the launchd job; installing/activating it is a separate,
  explicit step the user runs themselves.
- Resolving the Phase 3 modeling blocker ("fundamentals have no point-in-time persistence") —
  this pipeline incidentally starts accumulating dated fundamentals snapshots over time, which
  could help that effort eventually, but that's a side effect, not a design goal here.

## 4. Candidate universe

A new bundled file, `data/universe/sp500_constituents.csv`, with columns `ticker,name`. Loaded
once per refresh run, normalized through the existing `db.normalize_ticker`. This file is
checked into the repo and user-editable — replacing it with a different list (a different index,
a hand-picked set of 50 tickers, whatever) is a supported way to change what gets screened,
satisfying `CLAUDE.md`'s "screening criteria must be configurable, not hardcoded" at the universe
level, not just the filter level.

A new table, `universe_candidates` (`ticker` PK, `name`, `added_at`), is populated from this file
at the start of every refresh run (upsert; tickers removed from the file are left in the table
rather than deleted, so historical cached metrics for a since-removed ticker aren't silently
orphaned — removal is a decision the user can make explicitly later if ever needed).

## 5. Two refresh cadences, two jobs

| | Price-based signals | Fundamentals + market cap |
|---|---|---|
| **Data** | momentum_21d/63d, volatility_21d_annualized, drawdown_from_recent_high, rsi_14, zscore_vs_own_history, relative_return_21d_vs_benchmark (all from `desk/signals.py`, unchanged) | revenue_yoy_growth, net_income_yoy_growth, net_margin, operating_cash_flow_margin, cash_to_debt, liabilities_to_assets, price_to_sales (all from `desk/valuation.py`, unchanged), plus market_cap |
| **Cost per candidate** | Cheap — one bulk yfinance call covers many tickers (`prices._fetch_yfinance_batch`, already exists) | Expensive — one EDGAR call + one yfinance `.info` call *per ticker*, no bulk endpoint for either |
| **True update frequency** | Daily (new close every trading day) | Quarterly at most (next 10-Q/10-K) |
| **Cadence chosen** | **Daily** | **Weekly** |
| **Entrypoint** | `universe_refresh.py --kind price` | `universe_refresh.py --kind fundamentals` |

Running fundamentals more often than weekly would pay the expensive per-ticker cost for data that
essentially never changed. Running price signals only weekly would make momentum/volatility
screens look at up to a week of stale closes, defeating their purpose. Splitting the cadence is
the direct fix, not a compromise — per `CLAUDE.md` §4's "use configurable cache expiration based
on data type."

Both cadences are driven by the *same* script, `universe_refresh.py` (mirroring `nightly.py`'s
shape: a `Deps` dataclass for injected fetchers, a `run()`/`_run()` split for lock handling, one
`try/except` per ticker), with `--kind` selecting which half runs. They use separate lock files
(`data/universe_price.lock`, `data/universe_fundamentals.lock`) so a slow weekly fundamentals run
can never block the next day's price refresh.

## 6. Data model

Two new tables.

```sql
CREATE TABLE universe_candidates (
    ticker TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    added_at TEXT NOT NULL  -- ISO datetime, first time this ticker appeared in the candidate file
);

CREATE TABLE universe_metrics (
    ticker TEXT NOT NULL,
    metric_key TEXT NOT NULL,
    value REAL NOT NULL,
    category TEXT NOT NULL,       -- "growth" | "profitability" | "financial_health" |
                                   -- "valuation" | "quantitative_risk" | "market_cap"
    as_of TEXT,                   -- fundamentals: period_end; price signals: the trading day;
                                   -- NULL only if a metric genuinely has no natural as_of date
    source TEXT NOT NULL,         -- "edgar" | "yfinance"
    retrieved_at TEXT NOT NULL,   -- ISO datetime this value was actually fetched
    PRIMARY KEY (ticker, metric_key)
);
```

One row per (ticker, metric) — not one wide row per ticker — for the same reason
`desk/valuation.py`'s ratios are a dict keyed by metric rather than a fixed-column struct: a
metric that can't be computed for a given ticker is simply an absent row, never a `NULL` column
standing in for "missing" (`CLAUDE.md` §4). It also means adding a new metric later is an `INSERT`,
never a migration.

A screening query (Sub-project B's concern, but worth confirming here that this shape supports
it cheaply) pivots this with one `GROUP BY ticker` pass in Python — fine at ~500 tickers × ~13
metrics ≈ 6,500 rows, no index tuning needed beyond the existing primary key.

Refresh runs reuse the **existing** `runs` / `record_ticker` tables (`db.create_run`,
`db.record_ticker`, `db.finish_run`) with two new `kind` values, `"universe_price"` and
`"universe_fundamentals"` — no new run-tracking table. The existing Run Log page already renders
whatever's in `runs`, so these new runs become visible there for free (Sub-project B or a small
follow-up can give them nicer labels if `"universe_price"` reads awkwardly in that UI; out of
scope to polish here).

## 7. Fetch pipeline details

### Price refresh (`--kind price`)

Directly mirrors `nightly.py` step 1: for each candidate ticker, find `db.last_price_date` (the
existing `prices` table is reused as-is — a candidate ticker's price history is stored exactly
like a watchlist ticker's), backfill from there (or from `config.PRICE_HISTORY_DAYS` ago if new),
batch-fetch via `prices.fetch_prices`, `db.upsert_prices`. Then `signals.compute_for_ticker` per
ticker (already a pure function over stored prices, no new logic) and persist each resulting
metric as a `universe_metrics` row with `source="yfinance"` (or `"stooq"` if that ticker fell
back) and `as_of` = the trading day the signal was computed for.

### Fundamentals refresh (`--kind fundamentals`)

For each candidate ticker: `Edgar.fundamentals(ticker)` → `valuation.compute_ratios(fundamentals,
market_cap)` where `market_cap` comes from a new call to `company.overview(ticker)` (already
exists, already returns `None` on failure rather than raising). Persist each resulting ratio as a
`universe_metrics` row with `source="edgar"` and `as_of` = that ratio's `as_of` (already present
in `compute_ratios`'s output). `market_cap` itself is persisted as its own metric
(`category="market_cap"`, `source="yfinance"`).

A ticker with no SEC coverage (`Edgar.cik` raises `EdgarError` — the existing, already-documented
"ETFs and foreign private issuers often aren't" limitation) gets no fundamentals rows, logged via
`db.record_ticker(..., "failed", ...)`, and the run continues. This is expected to happen for a
real, non-trivial fraction of any 500-ticker list and is not a bug each time it does.

### Rate limiting (new)

Neither EDGAR nor yfinance currently has any throttling in this codebase — both are called at
"as fast as Python can loop," which was fine at watchlist scale (≤25 tickers) and is not fine at
candidate-universe scale (~500). New module `desk/fetch/throttle.py`:

```python
class RateLimiter:
    """Sleeps as needed to keep calls at or below `calls_per_second`, with exponential backoff
    (base 2, capped) applied by the caller on retryable failures (HTTP 429/5xx, timeouts)."""
```

Default pace: 2 requests/second for EDGAR (SEC's own guidance tops out around 10/sec; going
noticeably slower is deliberate headroom for a personal tool, not a measured requirement), 1
request/second for yfinance (no documented limit exists to tune against, so this is a
conservative default — see `docs/data_sources.md`'s existing note on yfinance's lack of SLA).
Both are `desk/config.py` constants, not hardcoded in the fetch functions, so they can be tuned
without a code change if reality says otherwise. A failed request retries up to 3 times with
backoff before that ticker is recorded as failed and the run moves on.

**Timing estimate** (not a guarantee, a sanity check this is actually feasible): ~500 tickers ×
2 requests (EDGAR fundamentals + yfinance market cap) at a blended ~1 req/sec ≈ 15-20 minutes for
a full weekly fundamentals refresh. Acceptable for an unattended weekly job; not something to run
synchronously from a page load.

## 8. Scheduling

`scripts/install_launchd.py` gains two more plist renderers, `com.stockdesk.universe-price`
(`StartCalendarInterval` daily, e.g. 1:00am — after the existing nightly job, same `uv run`
pattern) and `com.stockdesk.universe-fundamentals` (weekly — `StartCalendarInterval` supports a
`Weekday` key for this). Exactly like the existing nightly plist, this sub-project only *writes*
the plist files; copying them into `~/Library/LaunchAgents/` and running `launchctl bootstrap` to
actually activate them stays a manual, explicit step the user runs themselves — never done
automatically by this code.

## 9. Testing

- `desk/fetch/throttle.py`: unit tests for pacing (mocked clock) and backoff-then-give-up
  behavior, no real network calls.
- `universe_refresh.py`: tests mirroring `tests/test_nightly.py`'s style — injected fake
  `Edgar`/price-fetcher/`company.overview`, asserting: a run populates `universe_metrics`
  correctly, a failing ticker doesn't abort the run, `universe_candidates` upserts from a fixture
  CSV without duplicating or deleting rows for removed tickers, and `record_ticker`/`runs` end up
  correctly populated for both `--kind` values.
- `desk/db.py`: unit tests for the new table's upsert functions (`upsert_universe_candidates`,
  `upsert_universe_metrics`) — round-trip and overwrite-on-rerun behavior.
- No test depends on live EDGAR/yfinance network access, consistent with the rest of this test
  suite.

## 10. Interface Sub-project B will consume

So B can be designed against something concrete: a new `db.py` read function,
`universe_metrics_wide(conn) -> list[dict]`, returning one dict per candidate ticker with
whatever metrics it actually has (`{"ticker": ..., "name": ..., "revenue_yoy_growth": 0.12, ...}`
— missing metrics simply absent from the dict, not `None`), plus each metric's `as_of` and
`retrieved_at` available via a parallel lookup if the UI wants to surface staleness. This is the
only thing B needs from A; B does not read `universe_metrics` directly.

## 11. Risks / open questions carried forward (not blocking this spec)

- The ~15-20 minute timing estimate in §7 is unverified against the real EDGAR/yfinance
  endpoints at this volume — Sub-project A's implementation plan should include an early
  real-data timing check (even a 50-ticker subset) before writing the full 500-ticker version,
  so a bad estimate surfaces early rather than at the end.
- `data/universe/sp500_constituents.csv`'s initial contents need to come from somewhere
  authoritative (not hand-typed) — the implementation plan should specify sourcing it once
  (e.g. a documented one-time fetch from a reliable constituents list) and committing the
  resulting static file, rather than scraping it live on every refresh.
