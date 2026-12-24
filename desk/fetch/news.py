"""Company news from Finnhub's free tier."""
from __future__ import annotations

from datetime import date, datetime, timezone

import requests

from desk import config
from desk.fetch.http import HttpGetter

FINNHUB_URL = "https://finnhub.io/api/v1/company-news"


class NewsError(RuntimeError):
    pass


def company_news(ticker: str, since: date, until: date, api_key: str, session: HttpGetter = requests,
                 limit: int = config.NEWS_LIMIT) -> list[dict]:
    if not api_key:
        raise NewsError("FINNHUB_API_KEY is not set in .env")
    resp = session.get(FINNHUB_URL, params={"symbol": ticker, "from": since.isoformat(), "to": until.isoformat(),
                                            "token": api_key}, timeout=30)
    resp.raise_for_status()
    items = sorted(resp.json() or [], key=lambda a: a.get("datetime", 0), reverse=True)
    items = [a for a in items if a.get("url")][:limit]
    out = []
    for a in items:
        ts = a.get("datetime")
        out.append({
            "headline": a.get("headline", ""),
            "summary": (a.get("summary") or "")[:600],
            "source": a.get("source", ""),
            "published": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None,
            "url": a["url"],
        })
    return out
