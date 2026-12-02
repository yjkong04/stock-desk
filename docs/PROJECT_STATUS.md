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
- [x] **Historical fundamentals parsing** (PR #1, merged `59b81c8`): `Edgar.history()` returns
  every reported periodic value per metric; the Research page's Fundamentals section gained a
  trend chart and a "Growth" (YoY) category in Valuation; a real bug was caught by eyeballing
  real AAPL/MSFT data in the browser — quarterly and full-fiscal-year totals were being mixed in
  the same trend series (`edgar.quarterly_only`, `f842e5a`) — and a trailing-twelve-month toggle
  was added to smooth real seasonality once the mixing bug was fixed (`ca2ab7e`). See
  `docs/decisions/0004-historical-fundamentals.md`.

## In progress

- [ ] **Composite investment-quality scoring** (`feature/composite-scoring` branch): a
  CLAUDE.md §6 composite score across Growth/Profitability/Financial health/Valuation/
  Quantitative & risk, built from data already in `desk/valuation.py`/`desk/signals.py`. Proposal
  (category structure, weights, normalization approach) written up in
  `docs/decisions/0005-composite-scoring.md` and awaiting sign-off before implementation —
  CLAUDE.md's literal 6-category table isn't honestly implementable yet (no data backs a
  "Business quality"/competitive-moat signal), so the doc proposes 5 categories instead and asks
  for explicit confirmation rather than deciding unilaterally.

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

- `233250a` — `feat(data): add YoY growth rates to the Research page's valuation section`
- `fb2bf51` — `feat(ui): show a fundamentals trend chart on the Research page`
- `b9455a6` — `feat(data): parse full fundamentals history, not just the latest value`
- `fce8d6e` — `fix(ui): lay out Research page section cards two-by-two`
- `26bedc1` — `feat(ui): add Research page for any US-listed ticker`
- `8ab3156` — `feat(data): search SEC-registered US tickers by name or symbol`

## Next recommended task

Verify the Research page against real tickers in a browser — the trend chart and growth rates
are only covered by `streamlit.testing.v1.AppTest` tests with injected fake data (same
verification gap noted for the rest of the Research page); nobody has confirmed what a real
multi-year SEC filing history actually looks like rendered, or how it handles companies with
sparse/irregular filing history. After that, Stock Discovery/Screening (CLAUDE.md §3A, Phase 4)
is the next unbuilt functional area.
