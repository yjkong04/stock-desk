"""Daily open/close prices. yfinance first, Stooq as a fallback.

Neither source is truly unadjusted: both restate past open/close prices after a stock split (but not,
in yfinance's case, for dividends). desk/splits.py converts them back to what a real fill would have
paid before they're stored. For that, yfinance rows also carry "split_ratio" (new shares per old on
that date, or None). Stooq has no split data, so its rows don't have the key at all.
"""
from __future__ import annotations

import io
import logging
from datetime import date, timedelta
from typing import Protocol, cast

import pandas as pd
import requests

from desk.fetch.http import HttpGetter

STOOQ_URL = "https://stooq.com/q/d/l/"

log = logging.getLogger(__name__)


class PriceProvider(Protocol):
    """A single-ticker daily-price fetcher: given a ticker and a date range, returns a list of
    {"ticker","date","open","close","adj_close","source"} rows (adj_close may be None), plus
    "split_ratio" on every row if the source reports splits, or an empty list on total failure -- never raises. `fetch_stooq` already conforms to this shape;
    `fetch_yfinance_single` below is a single-ticker wrapper around the batch `fetch_yfinance`
    call that also conforms. A future provider (e.g. Tiingo, see
    docs/decisions/0003-historical-price-provider.md) should implement this same shape.

    This formalizes docs/decisions/0006-price-provider-interface.md's named contract. It does
    NOT change fetch_prices()/price_history()'s existing behavior or signatures -- those keep
    using the batch-shaped fetch_yfinance + per-ticker fetch_stooq exactly as before, so the
    nightly job and the Research page are unaffected. This Protocol exists so a new provider has
    something concrete to implement against; wiring one into fetch_prices()'s batch+fallback
    orchestration is a separate decision, not made here."""

    def __call__(self, ticker: str, start: date, end: date) -> list[dict]: ...


def _split_ratios(sub: pd.DataFrame) -> dict | None:
    """Row label -> split ratio. A split on a day without a price moves to the next priced day, which
    is the first one trading in new shares. None if there's no such day yet: the split can't be placed."""
    out: dict = {}
    pending = 1.0
    for idx, r in sub.iterrows():
        if pd.notna(r["Stock Splits"]) and r["Stock Splits"] > 0:
            pending *= float(r["Stock Splits"])
        if pending != 1.0 and pd.notna(r["Open"]) and pd.notna(r["Close"]):
            out[idx] = pending
            pending = 1.0
    return out if pending == 1.0 else None


def frame_to_rows(df: pd.DataFrame, tickers: list[str], source: str) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    failed: list[str] = []
    for t in tickers:
        if isinstance(df.columns, pd.MultiIndex):
            if t not in df.columns.get_level_values(0):
                failed.append(t)
                continue
            # With two-level columns, df[ticker] is that ticker's whole table, not a single column.
            sub = cast(pd.DataFrame, df[t])
        else:
            sub = df
        # Yahoo sometimes serves 0 where it has no price. That's a missing price, not a real one.
        sub = sub.assign(Open=sub["Open"].where(sub["Open"] > 0), Close=sub["Close"].where(sub["Close"] > 0))
        # Taken before incomplete rows are dropped: a split can land on a day without a price.
        ratios = _split_ratios(sub) if "Stock Splits" in sub.columns else None
        sub = sub.dropna(subset=["Open", "Close"])
        if sub.empty:
            failed.append(t)
            continue
        has_adj = "Adj Close" in sub.columns
        for day, (idx, r) in zip(pd.to_datetime(sub.index), sub.iterrows()):
            adj = r["Adj Close"] if has_adj else None
            row = {"ticker": t, "date": day.date().isoformat(),
                   "open": float(r["Open"]), "close": float(r["Close"]),
                   "adj_close": float(adj) if pd.notna(adj) else None, "source": source}
            if ratios is not None:
                row["split_ratio"] = ratios.get(idx)
            rows.append(row)
    return rows, failed


def fetch_yfinance(tickers: list[str], start: date, end: date) -> tuple[list[dict], list[str]]:
    import yfinance as yf

    df = yf.download(tickers, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                     auto_adjust=False, actions=True, progress=False, group_by="ticker", threads=False)
    if df is None:
        # fetch_prices catches this and falls back to Stooq, as it does for any other yfinance failure.
        raise RuntimeError("yfinance returned no data")
    return frame_to_rows(df, tickers, "yfinance")


def fetch_yfinance_single(ticker: str, start: date, end: date) -> list[dict]:
    """Single-ticker PriceProvider-conforming wrapper around the batch fetch_yfinance call --
    for a caller that wants the named provider contract directly, rather than going through
    fetch_prices()'s batch+per-ticker-fallback orchestration."""
    rows, failed = fetch_yfinance([ticker], start, end)
    return [] if ticker in failed else rows


def fetch_stooq(ticker: str, start: date, end: date, session: HttpGetter = requests) -> list[dict]:
    # Already matches PriceProvider's (ticker, start, end) -> list[dict] shape. Can still raise
    # on an HTTP error (callers like fetch_prices already wrap it in try/except for that).
    resp = session.get(STOOQ_URL, params={"s": f"{ticker.lower()}.us", "i": "d",
                                          "d1": start.strftime("%Y%m%d"), "d2": end.strftime("%Y%m%d")}, timeout=30)
    resp.raise_for_status()
    try:
        df = pd.read_csv(io.StringIO(resp.text))
    except Exception:
        return []
    if not {"Date", "Open", "Close"} <= set(df.columns) or df.empty:
        return []
    df = df.dropna(subset=["Open", "Close"])
    # Stooq's CSV has no adjusted-close column; adj_close stays None for these rows.
    return [{"ticker": ticker, "date": str(r["Date"]), "open": float(r["Open"]), "close": float(r["Close"]),
             "adj_close": None, "source": "stooq"} for _, r in df.iterrows()]


def price_history(ticker: str, days: int = 400, *, primary=fetch_yfinance, fallback=fetch_stooq) -> list[dict]:
    """On-demand price history for a single ticker, for the Research page (not the nightly batch).

    Reuses fetch_prices's yfinance-then-Stooq fallback; never raises so a Streamlit page can
    degrade gracefully (an empty list) instead of crashing on a bad ticker or provider outage.
    """
    end = date.today()
    start = end - timedelta(days=days)
    try:
        rows, _failed = fetch_prices([ticker], start, end, primary=primary, fallback=fallback)
    except Exception as e:
        log.warning("price_history failed for %s (%s)", ticker, type(e).__name__)
        return []
    ticker_rows = [r for r in rows if r["ticker"] == ticker]
    return sorted(ticker_rows, key=lambda r: r["date"])


def fetch_prices(tickers: list[str], start: date, end: date, *, primary=fetch_yfinance,
                 fallback=fetch_stooq) -> tuple[list[dict], list[str]]:
    try:
        rows, failed = primary(tickers, start, end)
    except Exception as e:
        # Log the type only: exception messages and URLs can carry API keys.
        log.warning("yfinance failed (%s); falling back to Stooq for %d tickers", type(e).__name__, len(tickers))
        rows, failed = [], list(tickers)
    still_failed: list[str] = []
    for t in failed:
        try:
            got = fallback(t, start, end)
        except Exception as e:
            log.warning("Stooq failed for %s (%s)", t, type(e).__name__)
            got = []
        if got:
            rows.extend(got)
        else:
            still_failed.append(t)
    return rows, still_failed
