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


from desk import portfolio  # noqa: E402


class FakeAnalysis:
    """Stands in for analyst.TickerAnalysis in ledger tests."""

    def __init__(self, action: str = "buy", confidence: str = "medium"):
        self.action = action
        self.thesis = "Test thesis"
        self.evidence = []
        self.risks = ["Test risk"]
        self.confidence = confidence
        self.invalidation = "Test invalidation"


def make_proposal(conn, ticker="AAA", action="buy", size_pct=0.1, as_of=date(2026, 11, 23),
                  confidence="medium") -> int:
    now = datetime(2026, 11, 24, 5, 0, tzinfo=UTC)
    run_id = db.create_run(conn, as_of, "nightly", now)
    return portfolio.create_proposal(
        conn, run_id=run_id, ticker=ticker, as_of_date=as_of, analysis=FakeAnalysis(action, confidence),
        size_pct=size_pct, rule_note=None, incomplete_data=False, late=False, now=now)
