"""Shared test helpers and fakes. Never put real holdings data here."""
from __future__ import annotations

from datetime import date, datetime, timezone

from desk import db

UTC = timezone.utc


def seed_prices(conn, ticker: str, days: dict[date, tuple[float, float]]) -> None:
    """days maps a date to (open, close)."""
    db.upsert_prices(
        conn,
        [{"ticker": ticker, "date": d.isoformat(), "open": o, "close": c, "source": "test"} for d, (o, c) in days.items()],
    )
