# 0003 — Keep yfinance as the primary historical-price provider for Phase 1

**Status**: Accepted.

## Context

`CLAUDE.md` §4 lists several candidate providers (yfinance, SEC EDGAR, Financial Modeling Prep,
Alpha Vantage, FRED) and requires evaluating rate limits, keys, coverage, and reliability before
integrating any of them. `stock-desk` already has yfinance (primary) + Stooq (fallback) working
in production for the paper-trading path, fetching 2,900+ rows successfully.

## Decision

Keep yfinance as the primary historical-price provider for Phase 1, now also extracting
`Adj Close` for research use (see `0002-adjusted-close-schema.md`). Do not switch providers.

## Alternatives considered

| Provider | Verdict |
|---|---|
| Tiingo | Better documented API and reliability than yfinance, but requires a free API key and a new integration. Reasonable *next* step if yfinance's known reliability risk (unofficial, undocumented endpoint) actually causes problems — not worth the switch cost today when yfinance already works. |
| Alpha Vantage | Free tier (25 req/day) is too restrictive for iterative dashboard use. Rejected. |
| Financial Modeling Prep | Good fundamentals coverage, but that's a Phase 2 (fundamentals) concern, and its free tier is limited enough that real use likely means a paid plan — a decision for the user, not to be made by default. |
| Polygon.io | Free tier is thin (delayed EOD only, 5 calls/min). Rejected for now. |

## Consequences

- Reliability risk is accepted, not solved: yfinance is an unofficial API and can break without
  notice. The existing Stooq fallback mitigates per-ticker failures; it does not mitigate a
  wholesale yfinance outage.
- If/when that risk materializes, Tiingo is the pre-evaluated next step — swapping it in should
  be a matter of implementing one new function matching `desk/fetch/prices.py`'s existing
  `fetch_prices(primary, fallback)` call shape, not a rewrite.
- This decision does not cover fundamentals data providers — that's Phase 2, separately decided.
