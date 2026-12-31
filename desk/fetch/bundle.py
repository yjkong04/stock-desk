"""Collects everything the analyst sees for one ticker on one night."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from desk import valuation


@dataclass
class TickerData:
    data: dict
    urls: set[str] = field(default_factory=set)
    missing: list[str] = field(default_factory=list)


def citable_urls(data: dict) -> set[str]:
    """Every URL in a bundle's data that an analysis may cite as evidence."""
    urls: set[str] = set()
    for key in ("new_filings", "insider_filings", "news"):
        items = data.get(key)
        if isinstance(items, list):
            urls.update(item["url"] for item in items if isinstance(item, dict) and item.get("url"))
    return urls


def _why(exc: Exception) -> str:
    # Type name only: request errors can carry URLs that contain API keys.
    return type(exc).__name__


def _annotate_fundamental(fact: dict) -> dict:
    """Label period type and keep as_of beside period_end so the prompt cannot blur mixed periods."""
    out = dict(fact)
    out.setdefault("as_of", fact.get("period_end"))
    if fact.get("start"):
        out.setdefault("period_type", "duration")
    else:
        out.setdefault("period_type", "instant")
    return out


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
            # Prefer history()+age filter so abandoned XBRL tags (2015 equity, 2017 capex, …)
            # never reach the LLM prompt. Fall back to fundamentals() for fakes that only
            # implement the snapshot method (unit tests).
            if hasattr(edgar, "history"):
                fresh = valuation.latest_fresh(edgar.history(ticker), day)
            else:
                fresh = {k: v for k, v in edgar.fundamentals(ticker).items()
                         if valuation.fact_is_fresh(v, day)}
            data["fundamentals"] = {k: _annotate_fundamental(v) for k, v in fresh.items()}
            if not data["fundamentals"]:
                missing.append("fundamentals (all figures older than "
                               f"{valuation.MAX_FACT_AGE_DAYS} days or unavailable)")
        except Exception as e:
            missing.append(f"fundamentals ({_why(e)})")

    try:
        data["news"] = news(ticker, news_since, day + timedelta(days=1))
    except Exception as e:
        missing.append(f"news ({_why(e)})")

    return TickerData(data=data, urls=citable_urls(data), missing=missing)
