"""Stock splits: put fetched prices on the basis they really traded at, and record the splits.

Yahoo and Stooq do NOT return truly unadjusted prices. As soon as a stock splits, they restate the
whole history: after a 10-for-1 split, last month's $1,000 close is served as $100. The paper ledger
needs the $1,000, because that is what a fill on that day paid. So prices are converted back to
"as traded" once, here, on their way into the database. Everything downstream can then rely on:

- `prices.open` / `prices.close` are the prices of that day, per share as shares existed that day.
- `splits` says how share counts change between two days (`db.split_factor`).

Splits are never "applied" to stored data. Share counts are worked out from fills + splits whenever
they're needed, so running a night twice can't count a split twice.
"""
from __future__ import annotations

import logging
import math
import statistics
from datetime import date
from fractions import Fraction

from desk import db

log = logging.getLogger(__name__)

# A provider sometimes lists a split without restating the prices before it. That can only be told
# apart from an ordinary overnight move when the split is big enough.
_MIN_RATIO_TO_CHECK = 1.5
# Overlapping days should match what's stored. A gap this large isn't a routine data correction.
_MAX_UNEXPLAINED_CHANGE = 1.2


def describe(ratio: float) -> str:
    """10.0 -> '10-for-1', 0.05 -> '1-for-20', 1.5 -> '3-for-2'."""
    f = Fraction(ratio).limit_denominator(1000)
    return f"{f.numerator}-for-{f.denominator}"


def _provider_restated(rows: list[dict], ex_date: str, ratio: float) -> bool:
    """Did the provider already divide the prices before this split by its ratio?

    If so, the price runs on smoothly across the split. If not, it jumps by about the ratio.
    `rows` must be sorted by date."""
    before = [r for r in rows if r["date"] < ex_date]
    after = [r for r in rows if r["date"] >= ex_date]
    if not before or not after or abs(math.log(ratio)) < math.log(_MIN_RATIO_TO_CHECK):
        return True
    jump = math.log(before[-1]["close"] / after[0]["open"])
    return abs(jump) < abs(jump - math.log(ratio))


def to_as_traded(rows: list[dict], splits: dict[str, float]) -> list[dict]:
    """Undo the provider's split adjustment for one ticker. `splits` maps ex-date to new shares per old."""
    rows = sorted(rows, key=lambda r: r["date"])
    restated = {ex: ratio for ex, ratio in splits.items() if _provider_restated(rows, ex, ratio)}
    out = []
    for r in rows:
        factor = math.prod(ratio for ex, ratio in restated.items() if ex > r["date"])
        out.append({**r, "open": r["open"] * factor, "close": r["close"] * factor})
    return out


def _unexplained_change(conn, ticker: str, rows: list[dict], through: date) -> float | None:
    """How far off the stored closes these rows are (as a multiple), or None if they broadly agree."""
    changes = []
    for r in rows:
        if r["date"] <= through.isoformat():
            stored = db.get_price(conn, ticker, date.fromisoformat(r["date"]), "close")
            if stored:
                changes.append(r["close"] / stored)
    if not changes:
        return None
    typical = statistics.median(changes)
    return typical if abs(math.log(typical)) > math.log(_MAX_UNEXPLAINED_CHANGE) else None


def store_prices(conn, fetched: list[dict], day: date) -> list[str]:
    """Save fetched prices up to `day` as traded, along with any splits. Returns notes for the run log.

    `fetched` may run past `day`: a split that took effect this morning has already changed the
    prices of `day`, and is only visible on this morning's row."""
    notes: list[str] = []
    by_ticker: dict[str, list[dict]] = {}
    for r in fetched:
        by_ticker.setdefault(r["ticker"], []).append(r)

    for ticker, rows in sorted(by_ticker.items()):
        # Only providers that report splits set this key (Stooq doesn't).
        splits_reported = all("split_ratio" in r for r in rows)
        reported = {r["date"]: r["split_ratio"] for r in rows if r.get("split_ratio")}
        known = db.splits_for(conn, ticker)
        new = {ex: ratio for ex, ratio in reported.items() if known.get(ex) != ratio}

        as_traded = [r for r in to_as_traded(rows, {**known, **reported}) if r["date"] <= day.isoformat()]
        checked = db.split_checked_through(conn, ticker)
        # Stored prices are something to compare with once checked. Before that, they are unless a known
        # split means they may be a mix of share bases, which this fetch is there to repair.
        if not new and (checked is not None or not known):
            change = _unexplained_change(conn, ticker, as_traded, checked or day)
            if change is not None:
                # Most likely a split the provider has priced in but not listed yet. Storing these rows
                # would mix two share bases, so leave the day unpriced; the next run fetches it again.
                notes.append(f"{ticker} prices ignored: they are {change:.3g}x the stored ones, "
                             "and no stock split is on record to explain it")
                continue

        for ex, ratio in sorted(new.items()):
            db.save_split(conn, ticker, ex, ratio, rows[0]["source"])
            notes.append(f"Stock split recorded: {ticker} {describe(ratio)} on {ex}")
        first_stored = db.first_price_date(conn, ticker)
        if new and first_stored and min(r["date"] for r in rows) > first_stored.isoformat():
            # The split may have been priced into older rows before it was listed. Fetch them all next time.
            db.clear_split_checked(conn, ticker)
        elif splits_reported:
            db.set_split_checked(conn, ticker, day)
        else:
            log.warning("No split data for %s from %s; it will be checked on a later run", ticker, rows[0]["source"])
        db.upsert_prices(conn, as_traded)  # commits the splits above in the same transaction
    return notes
