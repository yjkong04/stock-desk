# Project Status

Maintained by the orchestrator per `CLAUDE.md` §15.8. Updated after each meaningful milestone.
A task is only checked off once its acceptance criteria were actually met and verified, not
when code was merely written.

## Current phase

**Phase 3: Quantitative Modeling** (`CLAUDE.md` §12). Phases 1 (Foundation/Data Collection) and
2 (Fundamental Analysis) are complete — see "Completed milestones" below. Phase 3's v1 pipeline
exists and has been evaluated against real data, but neither model (linear regression, Ridge)
beats the baseline yet — see "Phase 3 quantitative modeling" below.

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
- [x] **Browser verification**: the `dashboard-verifier` agent uses the running dashboard on made-up data
  (`scripts/dashboard_check/`), and the `verifier-drill` skill tests it with hidden bugs. Results and open
  findings: `docs/development/dashboard-verifier.md`.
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

- [x] **Composite investment-quality scoring** (PR #2, commit `b5904ac`): a `docs/scoring_methodology.md`
  composite score across Growth/Profitability/Financial health/Valuation/Quantitative & risk —
  `desk/scoring.py` scores each metric 0–100 via sector-relative percentile rank against
  same-sector watchlist peers (falling back to a labeled absolute-threshold curve when fewer
  than 2 peers have a usable value), never defaults a missing metric/category to 0, and
  re-normalizes category weights around whatever's actually computable. Gives no overall score with
  fewer than 3 of the 5 categories. Rendered as the first
  card on the Research page. qa-reviewer caught a real bug before commit — growth-rate inputs
  weren't filtered through `edgar.quarterly_only()`, the same quarter/annual-mixing bug fixed in
  PR #1's trend chart, reintroduced via this new code path — fixed with a regression test. See
  `docs/decisions/0005-composite-scoring.md`.

- [x] **Universe + screening data pipeline** (Phase 4, Sub-project A): `universe_refresh.py`
  (`--kind price` daily, `--kind fundamentals` weekly) populates `universe_candidates`/
  `universe_metrics` for the bundled S&P 500 candidate list, reusing `desk/signals.py` and
  `desk/valuation.py` unchanged. New `desk/fetch/throttle.py` rate-limits EDGAR/yfinance calls
  that were previously unthrottled. Real timing check: a full refresh is ~8.6 minutes (not the
  spec's original 15-20 minute estimate). Run for real against the live `data/desk.db`
  (2026-12-05): 499/503 candidates got price signals (`BF.B`/`BRK.B` failed on a yfinance
  ticker-format mismatch, `AES`/`TECH` too new for enough history), 501/503 got fundamentals
  (same two format-mismatch failures), 484 have full ratio coverage. Follow-up: dotted share-class
  tickers are dashed for Yahoo/SEC lookups, and `AES`/`TECH` use CIK overrides when missing from
  `company_tickers.json`.
- [x] **Stock Discovery / Screening page** (Phase 4, Sub-project B): new "Screening" tab filters
  the cached candidate universe (`db.universe_metrics_wide()`) by one `st.slider` per metric with
  broad real coverage, defaulting to the full observed range so an untouched filter never
  excludes a ticker — including one missing that metric entirely. No live fetches. Per-row "Add
  to watchlist" reuses `db.add_ticker`. qa-reviewer caught two real bugs before commit: an exact
  `==` range comparison that float rounding (display-unit scaling) could spuriously trip, and a
  NaN-detection idiom that doesn't actually work in CPython — both fixed and regression-tested.
  See `docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md` section 10 for
  the interface this was built against.
- [x] **Stock splits in the paper ledger**: prices are stored as traded, splits are recorded in their own
  table, and share counts, cost basis, portfolio value and call scores are derived from fills + splits.
  Older databases are repaired on their first run. Tests: `tests/test_splits.py`,
  `tests/test_split_ledger.py`. See `docs/decisions/0008-stock-splits.md`. Not yet verified against a
  live Yahoo response containing a real split.
- [x] **Insider trade amounts**: `desk/fetch/form4.py` parses Form 4 XML (insider, role, date, code, shares,
  price, shares held after) for the nightly analyst and the Watchlist page, keeping open-market trades apart
  from grants, exercises and tax withholding. Tested on synthetic XML only, not yet against live SEC filings.

- [x] **Game-style dashboard**: Play, Practice and a leaderboard on top of the existing approve/reject
  loop, with its own visual style, four main pages and the rest under More. No database change. Tests:
  `tests/test_game.py`, `tests/test_practice.py`, `tests/test_play_page.py`. See
  `docs/development/game-dashboard.md`.

## In progress

- [x] **Hosted game Phase 2**: pure engines in `desk/hosted_game.py` (Option A settlement,
  $10,000 start) and `desk/slate.py` (daily 5-stock selector with cooldown / dual-class /
  sector hard constraints). Spec: `docs/development/hosted-game-phase2.md`. Merged via #29.
- [x] **Hosted game Phase 3**: Anthropic Messages API runner (`run_claude_api`,
  `STOCK_DESK_CLAUDE_RUNNER`) plus hosted next-session analyst (`desk/hosted_analyst.py`).
  Spec: `docs/development/hosted-game-phase3.md`. Merged via #30.
- [ ] **Hosted game Phase 4** (draft PR): Neon schema (`db/hosted_schema.sql`), nightly
  publisher (`scripts/hosted_nightly.py` + Actions), Next.js app in `web/` (Day-0 anonymous
  play, sizing, practice blitz, scoreboard, share, events). Spec:
  `docs/development/hosted-game-phase4.md`. Deploy notes:
  `docs/development/hosted-game-deploy.md`.

## Phase 3 quantitative modeling — v1 pipeline built and evaluated; no model yet usable

- [x] **Blocker identified and scoped around**: fundamentals have no point-in-time persistence
  (`desk/fetch/edgar.py` fetches live, no as-of/filing-date snapshot) — fundamentals-based
  features remain out of scope for v1; see `docs/modeling_methodology.md`.
- [x] **`desk/features/price_features.py`**: point-in-time-safe, pooled cross-sectional feature
  rows built from `desk/signals.py`, reused rather than redefined.
- [x] **`desk/models/baselines.py`, `training.py`, `evaluation.py`**: historical-average baseline,
  plain linear regression (`training.linear_predict_fn`), Ridge regression
  (`training.ridge_predict_fn`), chronological walk-forward evaluation with
  MAE/RMSE/directional-accuracy/rank-correlation, and `training.compare_to_baseline` which
  decides — from the actual pooled metrics, not a hardcoded claim — whether each model beat the
  baseline. Unit-tested against synthetic fixtures (`tests/test_price_features.py`,
  `tests/test_baselines.py`, `tests/test_training.py`, `tests/test_evaluation.py`).
- [x] **Run against the real `data/desk.db`** (2026-12-03, re-run after adding linear
  regression): 20 watchlist tickers + SPY, 2,306 pooled rows across 118 distinct trading days,
  1-week horizon, 5 walk-forward folds (the max the data supports). **Result: neither linear
  regression nor Ridge beats the historical-average baseline** — MAE/RMSE essentially tied
  (linear slightly better than Ridge, both slightly worse than baseline), directional accuracy
  for both (47.7% / 48.1%) is *below* both the baseline's (52.7%) and a coin flip. Linear scoring
  almost identically to Ridge rules out "Ridge's regularization is the problem" as the
  explanation — the real bottleneck is weak signal in price-only features at this horizon, not
  model complexity. See `docs/modeling_methodology.md` for the full numbers and the finding that
  both models score fewer rows early on because `momentum_63d` needs 63 days of history this
  dataset doesn't have yet for the earliest folds. This is a documented negative result, not a
  bug.
- [x] **Label leak fixed** (2026-12-24): those numbers were trained partly on returns that ended inside the test
  period. Corrected and re-run on 132 trading days; neither model beats the baseline. See
  `docs/modeling_methodology.md`.
- [x] **`desk/ui/pages/model_performance_page.py`** (new "Model Performance" tab): shows the
  walk-forward comparison (baseline, linear, Ridge) above, live against the real database, with
  explicit coverage/fold caveats. Deliberately **not** a Predictions page/tab — since neither
  model has earned a place as a live forecast yet, showing one would violate `CLAUDE.md` §10.
  `AppTest`-covered (`tests/test_model_performance_page.py`): renders with real seeded history,
  and handles an empty watchlist without a misleading empty table.
- [ ] **1-month/3-month horizons**: still deferred — not enough calendar history to walk-forward
  over yet (unchanged from the original scoping call).
- [ ] **Re-run the evaluation periodically** as nightly price history accumulates — the current
  numbers are based on 118 trading days and may look very different with more.
- [ ] **A real Predictions page/tab**: blocked on a model actually beating the baseline. Not
  started, and not scheduled until that evidence exists.

## Pending (Phase 1 / early Phase 2)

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

## Addendum (2026-12-03)

- [x] **`PriceProvider` interface formalized** (decision 0006): `desk/fetch/prices.py` now
  defines a `PriceProvider` `Protocol` (single-ticker: `(ticker, start, end) -> list[dict]`).
  `fetch_yfinance` changed from a batch to a single-ticker function conforming to the protocol
  (the batch HTTP call is kept as a private `_fetch_yfinance_batch` helper used only by
  `fetch_prices`'s nightly-job default); `fetch_stooq` already conformed. `price_history` now
  calls `primary`/`fallback` directly as single-ticker providers instead of delegating through
  `fetch_prices`. No schema change, no behavior change to the nightly job. Full suite passes via
  `uv run pytest` (this project's actual dependency-managed environment — see note below):
  268/268.

## Note on environment (2026-12-03)

`uv sync` + `uv run pytest`/`uv run streamlit run app.py` is the correct way to run this project
— `pyproject.toml`/`uv.lock` already declare every dependency (`streamlit`, `pandas-market-
calendars`, `scikit-learn`, etc.) via `uv`. Running `python`/`pip` directly can silently hit a
different, unrelated Python interpreter on this machine and produce misleading "missing module"
errors that have nothing to do with this project — confirmed `.venv` has everything it needs.

## Next recommended task

Three independent threads, either is reasonable to pick up next:

1. **Phase 4 wrap-up**: verify the Screening page against real tickers in a browser (so far only
   `AppTest`-verified), and decide whether to activate the daily/weekly launchd jobs
   (`scripts/install_launchd.py` writes but never activates them) so the cached data stays fresh
   without a manual re-run. A natural follow-up once that's stable: sector-relative scoring
   (`desk/scoring.py`) against the full ~500-candidate set, which finally has enough peers to
   mostly avoid the absolute-threshold fallback the Research page still falls back to today.
2. **Phase 3 continuation**: linear regression scoring almost identically to Ridge (see above)
   is evidence the bottleneck is weak signal in the current price-only features, not model
   complexity or regularization strength — so the next modeling step should be either (a)
   re-running this same evaluation as nightly price history accumulates past ~118 trading days,
   since 118 days is a thin sample and the "no signal" conclusion could still be noise, or (b)
   adding genuinely new features once there's a safe source for them (fundamentals are still
   blocked on point-in-time persistence). Tuning Ridge's `alpha` further is *not* the
   recommended next move — this evaluation already shows that's not where the problem is.
3. **Phase 1 wrap-up**: verify the Investment Score section against real tickers in a browser
   with a few same-sector watchlist tickers actually populated — the sector-adjusted-vs-fallback
   path is only covered by `AppTest`/unit tests with injected fake peers; nobody has confirmed
   the real peer-count/labeling behaves sensibly when the watchlist genuinely has 2+ tickers in
   the same real yfinance sector string.
