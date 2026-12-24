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


import requests  # noqa: E402


class FakeResponse:
    def __init__(self, text: str = "", json_data=None, status: int = 200):
        self.text, self._json, self.status_code = text, json_data, status

    @property
    def content(self) -> bytes:
        return self.text.encode()

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class FakeSession:
    """Routes GET requests by exact URL (query params are passed separately)."""

    def __init__(self, routes: dict[str, FakeResponse]):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        if url not in self.routes:
            return FakeResponse(status=404)
        return self.routes[url]


from desk import market_calendar as mc  # noqa: E402


class FakeYahoo:
    """Daily prices the way Yahoo serves them: once a split has happened, all earlier prices are restated.

    `traded` is each ticker's price before any split, constant so that every change comes from a split."""

    def __init__(self, traded: dict[str, float], splits: dict[str, dict[date, float]]):
        self.traded, self.splits = traded, splits

    def __call__(self, tickers, start, end, today=None):
        today = today or end
        rows = []
        for t in tickers:
            happened = {ex: ratio for ex, ratio in self.splits.get(t, {}).items() if ex <= today}
            price = self.traded[t]
            for ratio in happened.values():
                price /= ratio
            for d in mc.sessions(start, min(end, today)):
                rows.append({"ticker": t, "date": d.isoformat(), "open": price, "close": price,
                             "adj_close": price, "split_ratio": happened.get(d), "source": "test"})
        return rows, []


def fake_research_without_data(monkeypatch) -> None:
    """For whole-app tests that open every page: the Research page opens on the first watchlist ticker,
    which would otherwise fetch its prices and overview live."""
    from desk.fetch import company
    from desk.ui.pages import research_page

    monkeypatch.setattr(research_page, "_overview", lambda t: company.overview(t, loader=lambda _: {}))
    monkeypatch.setattr(research_page, "_price_history", lambda t: [])


def go_to(at, page: str):
    """Opens another dashboard page in the same session, like clicking its link. AppTest.switch_page only knows pages
    that are files, and ours are functions, so this looks the page up in what st.navigation registered."""
    url = "" if page == "Play" else page.lower().replace(" ", "-")
    at._page_hash = next(h for h, info in at._registered_pages.items() if info["url_pathname"] == url)
    return at.run()


def open_app(page: str = "Play"):
    """Runs the whole dashboard and opens one page. Only the open page renders, as in a browser."""
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    return at if page == "Play" else go_to(at, page)


def current_page(at) -> str:
    return next(info["url_pathname"] for h, info in at._registered_pages.items()
                if h == at._finished_page_script_hash) or "play"
