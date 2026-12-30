# Data + analyst accuracy (pre-launch)

## Scope

Fix stale SEC XBRL tag handling, ratio dating, universe ticker/price freshness, and
analyst citation grounding — building on PR #25/#27 rather than duplicating them.

## Approach

1. Extend `BACKUP_FACT_TAGS` for equity, capex, cash, long-term debt, and net income.
2. Keep the 240-day `valuation.recent()` gate; stamp every ratio `as_of` with
   `min(input_dates)` and omit when any input is stale.
3. Normalize dotted share-class tickers; override AES/TECH CIKs; predecessor fallback for
   sparse successor registrants (XOM).
4. Refuse Screening ranks when cached price signals are older than the last NYSE session.
5. Verify hold evidence URLs and dollar/percent figures against the nightly bundle; tighten
   the analyst prompt (falsifiable invalidation, S&P 500 wording, period labels).

## Acceptance

- Planted stale-tag fixtures (UNH equity, AMZN capex, PG/BAC cash, BRK.B/BF.B, hold URL,
  fabricated numbers) covered by unit tests.
- `make check` and `make ci` pass on the final HEAD.
- Existing `analyze_ticker` / CLI runner compatibility preserved.
