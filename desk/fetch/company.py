"""Company profile overview, for the Research page. yfinance only, best-effort.

yfinance's `.info` scraping is known-unreliable (see docs/data_sources.md) and this is called
live from the UI on every ticker lookup, so it must never raise or crash the page -- any failure
degrades to a dict of Nones, never fabricated values.
"""
from __future__ import annotations


def _default_loader(ticker: str) -> dict:
    import yfinance as yf

    return yf.Ticker(ticker).info


def overview(ticker: str, *, loader=None) -> dict:
    load = loader if loader is not None else _default_loader
    try:
        info = load(ticker)
    except Exception:
        info = {}
    if not isinstance(info, dict):
        info = {}
    return {
        "name": info.get("longName") or info.get("shortName"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "exchange": info.get("exchange"),
        "market_cap": info.get("marketCap"),
        "description": info.get("longBusinessSummary"),
    }
