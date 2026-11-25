"""Collects everything the analyst sees for one ticker on one night."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable


@dataclass
class TickerData:
    data: dict
    urls: set[str] = field(default_factory=set)
    missing: list[str] = field(default_factory=list)


def _why(exc: Exception) -> str:
    # Type name only: request errors can carry URLs that contain API keys.
    return type(exc).__name__


def gather(ticker: str, *, day: date, filings_since: date, news_since: date, recent_closes: list[dict],
           edgar, news: Callable[[str, date, date], list[dict]]) -> TickerData:
    data: dict = {"ticker": ticker, "as_of": day.isoformat(), "recent_closes": recent_closes}
    missing: list[str] = []

    if edgar is None:
        missing += ["SEC filings (not configured)", "fundamentals (not configured)"]
    else:
        try:
            data["new_filings"], data["insider_filings"] = edgar.filings(ticker, filings_since)
        except Exception as e:
            missing.append(f"SEC filings ({_why(e)})")
        try:
            data["fundamentals"] = edgar.fundamentals(ticker)
        except Exception as e:
            missing.append(f"fundamentals ({_why(e)})")

    try:
        data["news"] = news(ticker, news_since, day + timedelta(days=1))
    except Exception as e:
        missing.append(f"news ({_why(e)})")

    urls = {item["url"] for key in ("new_filings", "insider_filings", "news") for item in data.get(key, [])
            if item.get("url")}
    return TickerData(data=data, urls=urls, missing=missing)
