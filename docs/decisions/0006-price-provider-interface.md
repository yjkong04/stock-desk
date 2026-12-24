# 0006 — Formalize a `PriceProvider` interface (or explicitly decide not to)

**Status**: Implemented. Single-ticker shape chosen (see "Open question" below) —
`desk/fetch/prices.py` now defines a `PriceProvider` `Protocol`; `fetch_yfinance` is single-ticker
and conforms, `fetch_stooq` already did. The yfinance batch HTTP call is kept as a private
`_fetch_yfinance_batch` helper used only by `fetch_prices` (the nightly job's default `primary`).
`price_history` now calls `primary`/`fallback` directly instead of delegating through
`fetch_prices`, since it was already single-ticker. Two `tests/test_prices.py` fixtures needed
their `primary` callable's return shape updated from `(rows, failed)` to `rows` to match the new
contract — the rest of the existing suite passed unmodified, plus one new conformance test.

## Context

`docs/PROJECT_STATUS.md`'s "Pending" list has carried this item since Phase 1 began: `yfinance`
and Stooq are two free functions in `desk/fetch/prices.py`, loosely matched by the
`fetch_prices(primary, fallback)` call shape, but there's no named, documented contract a third
provider (e.g. Tiingo, pre-evaluated in `docs/decisions/0003-historical-price-provider.md` as the
upgrade path if yfinance's reliability becomes a real problem) would need to satisfy.

## What "formalize an interface" actually requires — the asymmetry problem

Reading `desk/fetch/prices.py` closely, `fetch_yfinance` and `fetch_stooq` are **not**
structurally interchangeable today, which is exactly what a real interface would need to fix:

| | `fetch_yfinance(tickers, start, end)` | `fetch_stooq(ticker, start, end, session=requests)` |
|---|---|---|
| Input | **batch** — a list of tickers in one call | **single ticker** per call |
| Return | `(rows, failed_tickers)` | `rows` only (no failure list) |
| Extra params | none | `session` (for test injection) |

`fetch_prices(primary, fallback)` papers over this by calling `primary` once for the whole batch,
then calling `fallback` once *per ticker* for whatever `primary` couldn't return — which only
works because `fetch_stooq`'s single-ticker shape happens to fit that per-ticker retry loop.
A real `PriceProvider` protocol would need to pick one shape (batch-with-partial-failure, or
single-ticker-only with the batching loop living outside the provider) and make both providers
conform to it — not a cosmetic rename, an actual signature change to one or both functions.

## Proposed decision

Adopt a single-ticker provider interface (`Protocol` or ABC — implementation detail, not a
decision point), since:
- `price_history()` (used by the Research page) is already single-ticker.
- The nightly batch job's multi-ticker `fetch_prices()` call can keep doing its own per-ticker
  fallback loop *around* single-ticker providers — which is close to what already happens for
  the fallback path today, so this is a smaller change than it looks.
- `fetch_yfinance`'s batch call is a real performance optimization (one HTTP request for N
  tickers instead of N requests) that shouldn't be thrown away — the interface change would be:
  keep an internal batch-fetch helper for yfinance specifically, but expose a single-ticker
  function matching the common shape for the *public* provider contract, with the batch
  optimization as an internal implementation detail of that one provider.

```python
class PriceProvider(Protocol):
    def __call__(self, ticker: str, start: date, end: date) -> list[dict]: ...
```

Each row keeps today's shape (`ticker`, `date`, `open`, `close`, `adj_close`, `source`) — no
schema change, just a named contract for the function shape.

## Explicitly out of scope

- No new provider is being added in this PR — this is purely about naming/typing the existing
  contract so Tiingo (or anything else) has something concrete to implement against later.
- No change to `desk/db.py`'s `prices` table schema.
- No change to the nightly job's actual fetch behavior/outcomes — this should be a refactor with
  no behavior change, verified by the existing `tests/test_prices.py` suite passing unmodified
  (plus new tests for the `Protocol` conformance itself).

## Open question for sign-off

Is single-ticker the right common shape (per above), or should the interface instead standardize
on **batch** (list of tickers in, `(rows, failed)` out) and have Stooq's fallback stay a
per-ticker special case outside the formal interface, closer to today's actual shape? The
single-ticker proposal costs a (believed-cheap) refactor of `fetch_yfinance`'s batching into an
internal detail; the batch proposal costs less code movement now but leaves Stooq (and any future
provider lacking a real batch endpoint) outside the named contract rather than conforming to it.
