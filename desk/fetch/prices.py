"""Daily open/close prices. yfinance first, Stooq as a fallback.

Prices are unadjusted on purpose: they match what a real fill would have paid.
"""
from __future__ import annotations

import io
import logging
from datetime import date, timedelta
from typing import Protocol, runtime_checkable

import pandas as pd
import requests

STOOQ_URL = "https://stooq.com/q/d/l/"

log = logging.getLogger(__name__)


@runtime_checkable
class PriceProvider(Protocol):
    """Common contract for single-ticker price fetchers (see docs/decisions/0006).

    Returns an empty list rather than raising when no data is available for the ticker, so
    callers (`price_history`, `fetch_prices`) can fall back without special-casing exceptions.
    """

    def __call__(self, ticker: str, start: date, end: date, /) -> list[dict]: ...


def frame_to_rows(df: pd.DataFrame, tickers: list[str], source: str) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    failed: list[str] = []
    for t in tickers:
        if isinstance(df.columns, pd.MultiIndex):
            if t not in df.columns.get_level_values(0):
                failed.append(t)
                continue
            sub = df[t]
        else:
            sub = df
        sub = sub.dropna(subset=["Open", "Close"])
        if sub.empty:
            failed.append(t)
            continue
        has_adj = "Adj Close" in sub.columns
        for idx, r in sub.iterrows():
            adj = r["Adj Close"] if has_adj else None
            rows.append({"ticker": t, "date": pd.Timestamp(idx).date().isoformat(),
                         "open": float(r["Open"]), "close": float(r["Close"]),
                         "adj_close": float(adj) if pd.notna(adj) else None, "source": source})
    return rows, failed


def _fetch_yfinance_batch(tickers: list[str], start: date, end: date) -> tuple[list[dict], list[str]]:
    """Batch yfinance call: one HTTP request for N tickers instead of N requests.

    Kept as an internal helper (not part of the public `PriceProvider` contract) so
    `fetch_prices`'s nightly batch job retains this performance optimization while the public
    `fetch_yfinance` below exposes the single-ticker shape every provider conforms to.
    """
    import yfinance as yf

    df = yf.download(tickers, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                     auto_adjust=False, progress=False, group_by="ticker", threads=False)
    return frame_to_rows(df, tickers, "yfinance")


def fetch_yfinance(ticker: str, start: date, end: date) -> list[dict]:
    rows, failed = _fetch_yfinance_batch([ticker], start, end)
    return [] if ticker in failed else rows


def fetch_stooq(ticker: str, start: date, end: date, session=requests) -> list[dict]:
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


def price_history(ticker: str, days: int = 400, *, primary: PriceProvider = fetch_yfinance,
                  fallback: PriceProvider = fetch_stooq) -> list[dict]:
    """On-demand price history for a single ticker, for the Research page (not the nightly batch).

    Calls the yfinance-then-Stooq `PriceProvider`s directly; never raises so a Streamlit page can
    degrade gracefully (an empty list) instead of crashing on a bad ticker or provider outage.
    """
    end = date.today()
    start = end - timedelta(days=days)
    try:
        rows = primary(ticker, start, end)
    except Exception as e:
        log.warning("yfinance failed for %s (%s); falling back to Stooq", ticker, type(e).__name__)
        rows = []
    if not rows:
        try:
            rows = fallback(ticker, start, end)
        except Exception as e:
            log.warning("Stooq failed for %s (%s)", ticker, type(e).__name__)
            rows = []
    ticker_rows = [r for r in rows if r["ticker"] == ticker]
    return sorted(ticker_rows, key=lambda r: r["date"])


def fetch_prices(tickers: list[str], start: date, end: date, *, primary=_fetch_yfinance_batch,
                 fallback: PriceProvider = fetch_stooq) -> tuple[list[dict], list[str]]:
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
