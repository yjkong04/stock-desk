# Hosted game Phase 2 — settlement + slate selector

## Scope

Pure `desk/` engines for the hosted daily game, without replacing the local Streamlit
portfolio or approve/reject points game.

| Piece | Module | Notes |
|---|---|---|
| Settlement (Option A) | `desk/hosted_game.py` | $10,000 start (Yejin override); default 20%/pick; gross open→next open |
| Slate selector | `desk/slate.py` | Exact 5, 10-session cooldown, dual-class CIK dedupe, ≤2/sector |
| Cached sector / CIK | `universe_candidates` columns + fundamentals refresh | No live network in unit tests |

## Behavior notes

- Settlement adds each pick's weighted excess to the S&P 500 return. This equals the weighted sum of returns,
  and a portfolio that only tracks the index matches it exactly.
- The selector fills every target bucket before using fallback picks.
- A failed profile fetch keeps the cached sector, issuer CIK and market cap, and says so in the run note.

## Acceptance

- Default / custom / zero / Trail / partial / missed-day / invalid allocations behave as specified.
- Split-adjusted open-to-open returns; user-facing strings say **S&P 500**, never SPY.
- Multi-day slate replay: no cooldown, dual-class, or sector violations; deterministic seed.
- Existing local portfolio / dashboard tests stay green (`make check`, `make ci`).

## Out of scope (later phases)

Hosted frontend, player auth, Anthropic API swap, share cards, practice blitz horizon.
