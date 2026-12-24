# Project Status

Maintained by the orchestrator per `CLAUDE.md` §15.8. Updated after each meaningful milestone.
A task is only checked off once its acceptance criteria were actually met and verified, not
when code was merely written.

## Current phase

**Phase 1: Foundation and Data Collection** (`CLAUDE.md` §12).

## Completed milestones

- [x] **Architecture decision**: extend the existing `stock-desk`/`desk/` structure rather than
  building a separate `stock-predictor/` tree. See `docs/decisions/0001-extend-existing-structure.md`.
- [x] **Data provider decision**: keep yfinance (primary) + Stooq (fallback) for Phase 1; Tiingo
  identified as the upgrade path if reliability becomes a problem. See
  `docs/decisions/0003-historical-price-provider.md`.
- [x] **Adjusted-close schema**: added a nullable `adj_close` column to the existing `prices`
  table (not a separate table), with a migration for existing databases. Commit `8b68d17`.
  Tests: `tests/test_db.py::test_prices_adj_close_defaults_to_none_and_round_trips`,
  `tests/test_prices.py::test_frame_to_rows_extracts_adjusted_close` — full suite passing
  (155/155) as of this commit.
- [x] **Agentic development infrastructure** (this change): `.claude/agents/*.md` role
  definitions, `docs/` structure, Git conventions.
- [x] **Automatic checks on GitHub**: `.github/workflows/checks.yml` runs pytest and Pyright on
  pull requests and pushes to `main`, with no secrets. Existing Pyright errors were fixed, and
  `tests/conftest.py` now fails any test that attempts a live `requests` or yfinance call.
- [x] **Ticker search**: `Edgar.search()` matches a free-text query against every SEC-registered
  US filer's ticker and company name (exact ticker, then prefix, then substring). Wired into the
  Watchlist page's add flow. Commit `8ab3156`. Known limitation: SEC-only, so ADRs/foreign
  private issuers that don't file domestically won't show up (accepted for now).
- [x] **Research page**: a standalone "Research" tab works for any US ticker, not just watchlist
  holdings — company overview (live yfinance estimate, explicitly labeled as such), historical
  performance (total/relative return using dividend-adjusted closes when available, max drawdown,
  21-day volatility, 50D/200D moving averages, price chart vs the existing `desk/metrics.py`/
  `desk/signals.py`), SEC-reported fundamentals, derived valuation/financial-health ratios
  (`desk/valuation.py`, computed only when every required input is present — P/E, P/B, EV/EBITDA,
  and P/FCF are explicitly flagged as not-yet-computable and why, not silently missing), and a
  free-text qualitative notes field persisted per ticker. Commit `26bedc1`. Built by
  data-engineer/financial-analyst/frontend-engineer subagents against interfaces fixed up front,
  reviewed by qa-reviewer before commit.
- [x] **Historical fundamentals parsing** (PR #1, merged `59b81c8`): `Edgar.history()` returns
  every reported periodic value per metric; the Research page's Fundamentals section gained a
  trend chart and a "Growth" (YoY) category in Valuation; a real bug was caught by eyeballing
  real AAPL/MSFT data in the browser — quarterly and full-fiscal-year totals were being mixed in
  the same trend series (`edgar.quarterly_only`, `f842e5a`) — and a trailing-twelve-month toggle
  was added to smooth real seasonality once the mixing bug was fixed (`ca2ab7e`). See
  `docs/decisions/0004-historical-fundamentals.md`.

- [x] **Composite investment-quality scoring** (PR #2, commit `b5904ac`): a CLAUDE.md §6
  composite score across Growth/Profitability/Financial health/Valuation/Quantitative & risk —
  `desk/scoring.py` scores each metric 0–100 via sector-relative percentile rank against
  same-sector watchlist peers (falling back to a labeled absolute-threshold curve when fewer
  than 2 peers have a usable value), never defaults a missing metric/category to 0, and
  re-normalizes category weights around whatever's actually computable. Rendered as the first
  card on the Research page. qa-reviewer caught a real bug before commit — growth-rate inputs
  weren't filtered through `edgar.quarterly_only()`, the same quarter/annual-mixing bug fixed in
  PR #1's trend chart, reintroduced via this new code path — fixed with a regression test. See
  `docs/decisions/0005-composite-scoring.md`.

- [x] **Stock splits in the paper ledger**: prices are stored as traded, splits are recorded in their own
  table, and share counts, cost basis, portfolio value and call scores are derived from fills + splits.
  Older databases are repaired on their first run. Tests: `tests/test_splits.py`,
  `tests/test_split_ledger.py`. See `docs/decisions/0008-stock-splits.md`. Not yet verified against a
  live Yahoo response containing a real split.
- [x] **Insider trade amounts**: `desk/fetch/form4.py` parses Form 4 XML (insider, role, date, code, shares,
  price, shares held after) for the nightly analyst and the Watchlist page, keeping open-market trades apart
  from grants, exercises and tax withholding. Tested on synthetic XML only, not yet against live SEC filings.

## In progress

- Nothing currently in progress.

## Scoped: Phase 3 quantitative modeling (not yet built)

ML scope was discussed and narrowed to fit what the data actually supports (see
`CLAUDE.md` §3C/§5). Not started — no code, no new modules yet.

- **Blocker found**: fundamentals have no point-in-time persistence. `desk/fetch/edgar.py`
  fetches live each call; nothing stores "what was known as of date X" with filing/availability
  dates. Using current fundamentals to build historically-labeled training rows would be exactly
  the look-ahead leakage `CLAUDE.md` §4/§5 prohibits. Fundamentals-based features are therefore
  **out of scope for v1** until historical fundamentals snapshots carry real as-of metadata — a
  data-engineering task, not a modeling one.
- **v1 feature set: price-only.** Reuse `desk/signals.py` (momentum 21d/63d, 21d annualized
  volatility, z-score, drawdown-from-high, RSI(14), relative return vs SPY) via a new
  `desk/features/price_features.py` — these are already point-in-time clean, computed only from
  historical closes.
- **Data check (2026-12-01)**: 20 watchlist tickers + SPY, ~139 trading days each
  (2026-05-14 → 2026-12-01; AAPL/MSFT/SPY have 142). This is thin — not enough calendar history
  for real walk-forward validation at the 1m/3m horizons.
- **v1 horizon: 1-week (5-day) only** (`config.HORIZONS["1w"]`), not 1m/3m — it's the only
  horizon with enough non-overlapping windows (~27) in ~7 months of history to walk-forward over
  meaningfully. 1m/3m deferred until more nightly price history accumulates.
- **Pool cross-sectionally across all 20 tickers** per date rather than one model per ticker —
  per-ticker there are only ~130 rows; pooled, ~2,600 rows, a more usable (still small) sample for
  Ridge/Lasso.
- **Baseline required first**: historical-average return, per `CLAUDE.md` §3C — a complex model
  is only kept if it beats this out-of-sample.
- Planned new modules: `desk/features/price_features.py`, `desk/models/baselines.py`,
  `desk/models/training.py`, `desk/models/evaluation.py` (chronological splits only, walk-forward,
  fold count always displayed alongside any result given how few folds currently exist).
- `docs/modeling_methodology.md` to be updated to document the low-confidence caveat on
  evaluation results until price history grows, before any result is shown anywhere in the UI.

## Pending (Phase 1 / early Phase 2)

- [ ] Decide whether/how a `PriceProvider` interface should be formalized (currently yfinance and
  Stooq are two free functions matched by the `fetch_prices(primary, fallback)` signature in
  `desk/fetch/prices.py` — functional, but not yet a named, documented contract).
- [ ] A real `StockholdersEquity` XBRL tag in `desk/fetch/edgar.py::FACT_TAGS` would unlock a
  non-approximate Price/Book ratio in `desk/valuation.py` (deliberately left out rather than
  approximated — see `valuation.missing_ratio_reasons()`).
- [ ] Shares-outstanding and/or EPS data (no current source) would unlock P/E and forward P/E.
- [ ] Capex data (no current source) would unlock free-cash-flow-based ratios (P/FCF).

## Blocked

- Nothing currently blocked.

## Known issues / technical debt

- `desk/fetch/company.py::overview` depends on `yfinance.Ticker().info`, which is documented as
  unreliable/inconsistent across tickers (`docs/data_sources.md`) — every field degrades to
  `None` rather than failing the page, but coverage quality in production hasn't been verified
  against real tickers yet (tests use an injected fake loader, no live network calls were made
  during development).
- No ML model exists yet; `docs/modeling_methodology.md` documents the rules it must follow when
  one is built, but there is nothing to evaluate yet.

## Recent commits

- `b5904ac` — `feat: composite investment-quality score on the Research page`
- `59b81c8` — `feat(data): parse historical fundamentals from SEC EDGAR` (PR #1, squash merge)
- `fce8d6e` — `fix(ui): lay out Research page section cards two-by-two`
- `26bedc1` — `feat(ui): add Research page for any US-listed ticker`
- `8ab3156` — `feat(data): search SEC-registered US tickers by name or symbol`

## Next recommended task

Verify the Investment Score section against real tickers in a browser with a few same-sector
watchlist tickers actually populated — the sector-adjusted-vs-fallback path is only covered by
`AppTest`/unit tests with injected fake peers; nobody has confirmed the real peer-count/labeling
behaves sensibly when the watchlist genuinely has 2+ tickers in the same real yfinance sector
string. After that, a backtesting capability (score-at-date vs. realized forward return, the
follow-up noted in decision 0005 for tuning category weights) or Stock Discovery/Screening
(CLAUDE.md §3A, Phase 4)
is the next unbuilt functional area.
