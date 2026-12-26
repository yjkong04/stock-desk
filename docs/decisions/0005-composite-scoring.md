# 0005 — Composite investment-quality scoring framework

**Status**: Accepted. Resolved per user sign-off (see "Decisions" below) — ready for
implementation.

## Context

The Research page (added in PR #1) shows a lot of real numbers — overview, historical
performance, SEC fundamentals, valuation ratios, growth rates — but nothing synthesizes them
into "roughly how strong does this look, and why." `CLAUDE.md` §6 calls for exactly this: a
composite score across business quality / growth / valuation / financial health / quantitative
outlook / risk, with every category's contributing metrics always visible, so a strong score can
never silently hide a real weakness (e.g. great growth + terrible balance sheet must not net out
to "looks fine").

`CLAUDE.md`'s suggested starting weights:

| Category | Weight |
|---|---:|
| Business quality | 25% |
| Growth | 20% |
| Valuation | 20% |
| Financial health | 15% |
| Quantitative outlook | 10% |
| Risk | 10% |

## The real constraint: what data actually exists to back each category

- **Growth**: `desk/valuation.py::compute_growth_rates` — `revenue_yoy_growth`,
  `net_income_yoy_growth`. Solid.
- **Valuation**: `desk/valuation.py::compute_ratios` — only `price_to_sales` right now (P/E,
  P/B, EV/EBITDA, P/FCF are all documented as not-yet-computable in
  `valuation.missing_ratio_reasons()`). Thin.
- **Financial health**: `cash_to_debt`, `liabilities_to_assets`. Reasonable.
- **Profitability** (not a CLAUDE.md §6 category by itself, but `compute_ratios` produces it):
  `net_margin`, `operating_cash_flow_margin`.
- **Quantitative outlook / Risk**: `desk/signals.py` — momentum (21d/63d), 21-day annualized
  volatility, z-score vs. own history, drawdown-from-high, RSI(14), return relative to SPY. All
  solid, already unit-tested, already used in the nightly paper-trading analyst.
- **Business quality**: **nothing exists for this specifically.** CLAUDE.md defines it as "is the
  company financially healthy and competitively positioned" — the financially-healthy half is
  covered by Financial health/Profitability above; "competitively positioned" (moat, competitive
  advantage) has no quantitative proxy anywhere in this codebase. The only place that concept
  lives today is the free-text Research Notes field on the Research page — user-entered opinion,
  not something a formula can score.

This means a literal implementation of CLAUDE.md's 6-category table isn't honestly possible yet
— a 25%-weighted "Business quality" score built only from margins would just be relabeled
Profitability wearing a bigger category name, which risks overstating what's actually being
measured (the opposite of CLAUDE.md §6's own warning against letting a composite conceal what it
doesn't actually know).

## Proposed category structure (v1)

Five categories instead of six, each named for what it actually measures, each with its metrics
always shown alongside the subscore (never just the rolled-up number):

| Category | Weight | Metrics | Source |
|---|---:|---|---|
| Growth | 20% | Revenue YoY, Net income YoY | `compute_growth_rates` |
| Profitability | 20% | Net margin, Operating cash flow margin | `compute_ratios` |
| Financial health | 20% | Cash-to-debt, Liabilities/assets | `compute_ratios` |
| Valuation | 20% | Price/Sales | `compute_ratios` |
| Quantitative & risk | 20% | Momentum (21d/63d), volatility, drawdown-from-high, RSI(14), relative return vs. SPY | `desk/signals.py` |

Equal 20% weights rather than CLAUDE.md's suggested split, because: (1) "Business quality" isn't
a separable measured category here, so folding its 25% into Profitability would overweight a
thin, single-sided signal; (2) CLAUDE.md explicitly calls its weights "initial research weights,
not objectively optimal" and requires they be configurable, not that they match the suggestion
exactly. Weights live in `desk/config.py` as a plain dict, same pattern as `HORIZONS`/
`FRED_SERIES`, so they're a one-line change later, not a code change.

A visible, permanent note: **this is a quantitative proxy for business quality, not a
replacement for judgment about competitive position** — the Research Notes field remains where
that judgment lives.

## Decisions

1. **Weights**: keep the 5-category, equal-20%-weight structure as the v1 default. The user wants
   these tunable over time against realized performance ("tweak them as you test out if
   stock-desk performs better than SPY") rather than fixed forever — that's a backtesting
   capability this codebase doesn't have yet (nothing currently ties the *score* to a forward
   return the way `desk/scorecard.py::calibration_score` already does for the paper-trading
   analyst's proposals). Tracked as a explicit follow-up below, not built in this PR. Weights live
   in `desk/config.py` as a plain dict either way, so adjusting them later is a one-line change.

2. **Normalization: sector-adjusted, not absolute thresholds.** Every metric is scored as a
   percentile rank against a peer group in the same sector, not against a fixed universal
   threshold.

   **Peer group source**: tickers already persisted in the local watchlist
   (`db.active_watchlist`) — the only bounded, real, locally-available ticker set this app
   has. ("Researched" tickers that aren't on the watchlist are never persisted anywhere —
   the Research page fetches them live and only Streamlit's in-process cache remembers them
   until the process restarts — so they can't reliably serve as peers across sessions.) For
   each watchlist ticker in the *same sector* as the ticker being scored (sector from
   `company.overview()["sector"]`), reuse the Research page's already-cached `_overview`/
   `_fundamentals_history` calls to get that peer's metrics — no new fetch machinery, no new
   rate-limit exposure beyond what viewing the Research page already causes.

   **Thin-peer fallback**: when fewer than `MIN_SECTOR_PEERS` (2) same-sector peers have a
   usable value for a given metric, that one metric falls back to a hand-picked absolute
   threshold (the original v1 proposal, kept only as a fallback) — and is visibly labeled
   "generic benchmark — not enough sector peers tracked yet" rather than silently presented as
   if it were a real sector comparison. This fallback is per-metric, not per-category, since
   peer coverage can vary metric-by-metric (a peer might have margins but not debt figures).

3. **Missing metrics**: a metric with no computable value (for either the scored company or a
   would-be peer comparison) is dropped from its category, and the category's weight
   re-normalizes across whatever metrics are actually present — never scored as 0. If an entire
   category has zero computable metrics for a given ticker, that category is excluded from the
   composite the same way, with the other categories' weights re-normalizing to fill the gap.

4. **Minimum data** (added 2026-12-26, approved by Yejin): no composite unless at least
   `scoring.MIN_CATEGORIES` (3) of the five categories can be scored. Decision 3 alone let one category
   become the whole score: a stock with prices but no financial statements could show 94.7 out of 100. The
   page now says there isn't enough data for an overall score and still shows the categories it can score,
   without weights. With three or four categories, it says how many the score is based on. Three is a
   judgment, a simple majority, not a fitted value. A category counts even if only one of its metrics has data.

## Explicitly out of scope for v1

- A real sector/index peer universe (S&P 500-by-sector or similar) — the watchlist-as-peer-group
  approach above is a deliberately scoped-down substitute for now; revisit once Stock
  Discovery/Screening (CLAUDE.md §3A) exists and actually builds a ticker universe.
- A true "Business quality"/moat category (needs data this codebase doesn't have and may never
  have in structured form — this is inherently a qualitative judgment).
- Using the score to drive or gate any trade proposal — this is a research/display feature only,
  completely separate from the nightly paper-trading analyst's proposal logic.
- Backtesting the score against forward returns to validate/tune weights — a real follow-up
  (per decision 1 above), not built here. Would need to persist scores with their as-of date and
  compare against each ticker's subsequent return, the same way `outcomes`/`calibration_score`
  already does for paper-trading proposals.
