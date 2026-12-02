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

## In progress

- [ ] **Historical fundamentals parsing** (`feature/historical-fundamentals` branch): `Edgar`
  currently keeps only the latest value per fundamentals tag; extending it to the full reported
  history so the Research page can show trend charts instead of single data points. See
  `docs/decisions/0004-historical-fundamentals.md`.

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

- `desk/fetch/edgar.py` fetches filings and now parses latest-snapshot fundamentals into
  structured numbers (`Edgar.fundamentals()`), but only the single latest value per tag — no
  historical trend across multiple periods yet, which CLAUDE.md §3B asks for ("show historical
  trends rather than relying exclusively on the latest financial snapshot").
- `desk/fetch/company.py::overview` depends on `yfinance.Ticker().info`, which is documented as
  unreliable/inconsistent across tickers (`docs/data_sources.md`) — every field degrades to
  `None` rather than failing the page, but coverage quality in production hasn't been verified
  against real tickers yet (tests use an injected fake loader, no live network calls were made
  during development).
- No ML model exists yet; `docs/modeling_methodology.md` documents the rules it must follow when
  one is built, but there is nothing to evaluate yet.

## Recent commits

- `26bedc1` — `feat(ui): add Research page for any US-listed ticker`
- `8ab3156` — `feat(data): search SEC-registered US tickers by name or symbol`
- `8b68d17` — `feat(data): store adjusted close prices alongside trading prices`
- `b957395` — `agentic developing and agent orchestration rules` (CLAUDE.md §15, by the user)
- `202deec` — `feat: add quant price signals and confidence calibration scoring`

## Next recommended task

Verify the Research page against real tickers in a browser (the agents that built it only ran
`streamlit.testing.v1.AppTest`-based tests with injected fake data — nobody has visually checked
layout, or confirmed `yfinance.Ticker().info` actually returns usable fields for a real ticker in
this environment). After that, historical (not just latest-snapshot) fundamentals parsing in
`desk/fetch/edgar.py` is the natural next step toward real Phase 2 fundamental analysis.
