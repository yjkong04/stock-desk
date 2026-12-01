# 0002 — Add `adj_close` to the existing `prices` table (not a separate table)

**Status**: Accepted (user confirmed: "b. option A"). Implemented in commit `8b68d17`.

## Context

The paper-trading path needs **unadjusted** prices (`desk/fetch/prices.py`: "match what a real
fill would have paid"). Research (total return, drawdown, CLAUDE.md §3B/§4) needs
**dividend/split-adjusted** prices. These are two different numbers for the same
`(ticker, date)`.

## Decision

Add a nullable `adj_close REAL` column to the existing `prices` table, rather than a second
table. `open`/`close` stay unadjusted; `adj_close` is populated from yfinance's `Adj Close` when
available, and left `NULL` for the Stooq fallback (which has no adjusted-close data) and for
rows fetched before this column existed. A migration (`desk/db.py::_migrate`) adds the column to
already-existing `data/desk.db` files via `ALTER TABLE`.

## Alternatives considered

- **Option B: a separate adjusted-prices table/path.** Rejected by the user in favor of Option A
  — one source of truth per `(ticker, date)`, one extra nullable column, no duplicated fetch
  logic or second cache-invalidation path to maintain.

## Consequences

- `db.get_price(conn, ticker, day, "adj_close")` can return `None` even when a row exists for
  that date — callers must handle that, unlike `open`/`close` which are `NOT NULL`. (This caught
  a real bug during implementation: `get_price` originally did `float(row[0])` unconditionally,
  which raised `TypeError` on a `NULL` `adj_close`; fixed to check `row[0] is None` first.)
- `desk/db.py::upsert_prices` defaults `adj_close` to `None` for any caller that doesn't supply
  it, so existing callers (the nightly job, test fixtures) didn't need to change.
