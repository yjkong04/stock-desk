# 0005 — Composite investment-quality scoring framework

**Status**: Proposed. Needs explicit sign-off on category structure and weights before
implementation starts (`CLAUDE.md` §15.9: financial modeling methodology is a "discuss before
building" decision, not a routine one).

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

## Normalization: the harder problem

Raw metrics aren't comparable (a 15% net margin and a 2.5x Price/Sales aren't on the same scale).
Turning each into a 0–100 subscore needs a mapping function per metric.

**Proposed v1 approach**: hand-picked absolute thresholds per metric (documented, defensible
reference points — e.g. net margin: 0% → 0 pts, 10% → 50 pts, 25%+ → 100 pts, linear between
points), not sector-relative percentile ranking. This is explicitly a limitation, not a hidden
assumption: `CLAUDE.md` §6 requires "account for sector differences" and "distinguish absolute
from industry-relative metrics," and this codebase has no peer/sector dataset yet (Stock
Discovery/Screening, CLAUDE.md §3A, doesn't exist — that's what would eventually supply sector
peers to rank against). Every subscore displayed must say "absolute threshold, not
sector-adjusted" next to it, not bury that caveat in a tooltip.

## Explicitly out of scope for v1

- Sector/industry-relative normalization (needs a peer dataset that doesn't exist yet).
- A true "Business quality"/moat category (needs data this codebase doesn't have and may never
  have in structured form — this is inherently a qualitative judgment).
- Using the score to drive or gate any trade proposal — this is a research/display feature only,
  completely separate from the nightly paper-trading analyst's proposal logic.

## Open questions for sign-off before implementation

1. Is the 5-category, equal-weight structure above acceptable, or should weights be uneven (and
   if so, what, and why)?
2. Is hand-picked absolute-threshold normalization (clearly labeled as not sector-adjusted)
   acceptable for v1, or should this wait until sector-relative data exists?
3. Where should missing metrics within a category reduce that category's weight (e.g. a company
   missing `cash_to_debt` because it reports zero long-term debt) vs. reduce its subscore to 0?
   Proposed: reduce the category's effective weight (re-normalize across whatever metrics are
   actually present) rather than penalize a company for a metric that's genuinely inapplicable —
   consistent with "never silently substitute missing values," applied to the scoring layer too.
