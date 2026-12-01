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
  definitions, `docs/` structure, Git conventions. Not yet merged to `main` — see Git Activity
  in the setup report.

## In progress

- Nothing currently in progress.

## Pending (Phase 1)

- [ ] Ticker search / lookup for arbitrary US-listed symbols (not just the watchlist).
- [ ] A standalone "Research" dashboard page: price chart, total return, max drawdown, moving
  averages, volatility, SPY comparison — reusing `desk/metrics.py`/`desk/signals.py`.
- [ ] Decide whether/how a `PriceProvider` interface should be formalized (currently yfinance and
  Stooq are two free functions matched by the `fetch_prices(primary, fallback)` signature in
  `desk/fetch/prices.py` — functional, but not yet a named, documented contract).

## Blocked

- Nothing currently blocked.

## Known issues / technical debt

- `desk/fetch/edgar.py` fetches filings but does not parse reported financial figures into
  structured numbers yet — needed before Phase 2 (fundamentals) can begin.
- No ML model exists yet; `docs/modeling_methodology.md` documents the rules it must follow when
  one is built, but there is nothing to evaluate yet.

## Recent commits

- `8b68d17` — `feat(data): store adjusted close prices alongside trading prices`
- `b957395` — `agentic developing and agent orchestration rules` (CLAUDE.md §15, by the user)
- `202deec` — `feat: add quant price signals and confidence calibration scoring`
- `28762ef` — `docs: add CLAUDE.md`

## Next recommended task

Ticker search/lookup (first item under "Pending" above) — it's the smallest independent piece
that unblocks the Research page, and it's a good one for hands-on learning: validating an
arbitrary symbol and handling the "not found" case cleanly.
