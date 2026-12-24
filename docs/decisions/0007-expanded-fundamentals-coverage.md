# 0007 — Expand EDGAR fundamentals coverage: shares outstanding/EPS, book equity, capex

**Status**: Proposed. No code yet — opened for review before implementation, per the user's
request to review Phase 1 wrap-up PRs before any building starts.

## Context

`desk/valuation.py::missing_ratio_reasons()` currently documents five textbook valuation ratios
this codebase cannot compute, and why:

| Ratio | Missing input |
|---|---|
| P/E | Shares outstanding or EPS |
| Forward P/E | Analyst estimates (out of scope — no provider integrated, not addressed here) |
| P/B | Shareholders' equity (a dedicated `StockholdersEquity` fact) |
| EV/EBITDA | Total debt incl. short-term, D&A (partially out of scope below) |
| P/FCF | Capital expenditures |

Three of these five are fixable with data SEC EDGAR already has and this codebase already knows
how to fetch (same `companyfacts` endpoint `Edgar.history()`/`Edgar.fundamentals()` already use)
— just not yet wired into `FACT_TAGS`. This PR scopes fixing those three.

## What's proposed, tag by tag

### Shares outstanding → unlocks P/E

**Real complication, not just "add a tag":** shares outstanding isn't in the `us-gaap` XBRL
namespace this codebase currently reads (`desk/fetch/edgar.py:102` hardcodes
`.get("facts", {}).get("us-gaap", {})`). It's typically reported under the `dei` (Document and
Entity Information) namespace, tag `EntityCommonStockSharesOutstanding`, with units in `"shares"`
— not `"USD"` like every tag `Edgar.history()`/`fundamentals()` currently handles. This means:
- `Edgar._load_companies`/`history`/`fundamentals` need a second namespace lookup (`dei`, not
  just `us-gaap`), and a non-USD unit path through the existing `facts.get(tag, {}).get("units",
  {}).get("USD")` pattern (shares go through `.get("shares")` instead).
- Once shares outstanding exists, P/E = `market_cap / (shares_outstanding * ???)` doesn't
  directly work — P/E needs *earnings per share*, which is `net_income / shares_outstanding`
  (already have `net_income`), then `price_per_share / eps`. Since this codebase already has
  `market_cap` (= price × shares, from yfinance) rather than a per-share price, the cleaner
  computation is `P/E = market_cap / net_income` directly (algebraically equivalent, no need to
  back out a per-share price) — this avoids introducing a new "price per share" concept into
  `desk/valuation.py` just to cancel it back out.

### `StockholdersEquity` → unlocks P/B

Simpler: `StockholdersEquity` is a standard `us-gaap` instant fact (same shape as the existing
`Assets`/`Liabilities` tags already in `FACT_TAGS`), so this is a same-pattern addition — add
`"stockholders_equity": ["StockholdersEquity"]` to `FACT_TAGS`, then `P/B = market_cap /
stockholders_equity`. `desk/valuation.py`'s existing comment ("total_assets minus
total_liabilities is a rough proxy, but a dedicated StockholdersEquity fact isn't fetched") is
resolved exactly as it already anticipated.

### Capex → unlocks P/FCF

Also a same-pattern `us-gaap` duration fact: `PaymentsToAcquirePropertyPlantAndEquipment` (the
standard capex tag; some filers also use `PaymentsForCapitalImprovements` or similar variants —
would need the same multi-tag fallback list pattern `revenue`/`long_term_debt` already use in
`FACT_TAGS`). `Free cash flow = operating_cash_flow - capex`, then `P/FCF = market_cap /
free_cash_flow`.

## Proposed `FACT_TAGS` additions

```python
FACT_TAGS = {
    ...  # existing seven entries unchanged
    "stockholders_equity": ["StockholdersEquity"],
    "capital_expenditures": ["PaymentsToAcquirePropertyPlantAndEquipment",
                             "PaymentsForCapitalImprovements"],
}
# Separate dict: dei namespace, different units ("shares" not "USD"), needs its own fetch path.
DEI_FACT_TAGS = {
    "shares_outstanding": ["EntityCommonStockSharesOutstanding"],
}
```

## Proposed `desk/valuation.py` additions

Three new ratios in `compute_ratios`, each guarded the same way every existing ratio is (only
computed when every required input is present and non-zero/non-None — never fabricated):
- `price_to_earnings = market_cap / net_income` (guard: `net_income > 0` — a loss-making company
  has no meaningful P/E; this codebase should show "not available" rather than a negative or
  near-infinite ratio, consistent with how traditional P/E is reported as "N/A" for unprofitable
  companies).
- `price_to_book = market_cap / stockholders_equity` (guard: `stockholders_equity > 0`).
- `price_to_free_cash_flow = market_cap / (operating_cash_flow - capital_expenditures)` (guard:
  the computed free cash flow `> 0`).

`missing_ratio_reasons()` shrinks to two entries (`forward_price_to_earnings`, `ev_to_ebitda`) —
both still genuinely out of scope (forward P/E needs analyst estimates from a provider this
codebase doesn't integrate; EV/EBITDA needs total debt including short-term, which still isn't
fetched, and D&A, which would need yet another tag — not bundled into this PR to keep scope
contained to the three ratios above).

## Explicitly out of scope

- EV/EBITDA (needs short-term debt + D&A — a separate, larger follow-up).
- Forward P/E (needs an analyst-estimates data provider — a new-provider decision, not a tag
  addition).
- Any change to the Growth/Profitability/Financial-health categories already computed.
- Any change to `desk/scoring.py`'s category weights — three new valuation-category metrics
  becomes richer input to the existing `valuation` category's percentile/threshold scoring, but
  the category structure itself (decision 0005) isn't revisited here.

## Open questions for sign-off

1. Is reading a second XBRL namespace (`dei`, for shares outstanding) an acceptable scope
   increase for this PR, or should shares outstanding be deferred to keep this PR to the two
   same-namespace, same-pattern additions (`StockholdersEquity`, capex)?
2. `price_to_earnings` as `market_cap / net_income` (skipping shares-outstanding/EPS as an
   intermediate concept entirely) — acceptable, or is a "real" per-share EPS figure wanted
   elsewhere on the Research page regardless of whether P/E needs it as an intermediate step?

## Correction, 2026-12-24: multiples use the last 12 months

`market_cap / net_income` above is only a P/E if `net_income` is a year's profit. The code used the latest
reported figure, usually one quarter, so P/E, P/S and P/FCF came out about four times too high. The operating
cash flow margin had a related problem: 10-Qs give cash flow for the year to date but revenue for the quarter.
All four now use `edgar.trailing_year()`: the last four quarters where they are all filed, otherwise last full
year + this year so far - the same part of last year. Without the filings for that, the ratio is left out.
Net margin and the balance-sheet ratios are unchanged.

Screening stores these ratios, so its figures stay wrong until the next
`python universe_refresh.py --kind fundamentals`, which also removes ratios that can't be recomputed.
