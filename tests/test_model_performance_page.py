from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from desk import config, db
from tests.helpers import fake_research_without_data, seed_prices

UTC = timezone.utc


def _paths(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")


def _seed_history(conn, ticker: str, base: float, n_days: int = 100) -> None:
    start = date(2026, 1, 1)
    days = {}
    for i in range(n_days):
        # a mild oscillation so momentum/volatility/RSI aren't all degenerate zero/constant values
        price = base + (i % 10) - 5 + i * 0.01
        days[start + timedelta(days=i)] = (price, price)
    seed_prices(conn, ticker, days)


def test_model_performance_page_renders_with_enough_history(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    db.add_ticker(conn, "AAPL", now)
    db.add_ticker(conn, "MSFT", now)
    _seed_history(conn, "AAPL", 150.0)
    _seed_history(conn, "MSFT", 300.0)
    _seed_history(conn, "SPY", 400.0)
    conn.close()
    fake_research_without_data(monkeypatch)

    app = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app, default_timeout=30).run()
    assert not at.exception

    texts = [m.value for m in at.tabs[7].markdown]
    assert any("pooled rows" in t for t in texts)
    assert any("Walk-forward folds" in t for t in texts)


def test_model_performance_page_handles_empty_watchlist(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    _paths(tmp_path, monkeypatch)
    db.connect(config.DB_PATH).close()  # create an empty db, no watchlist tickers

    app = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app, default_timeout=30).run()
    assert not at.exception

    texts = [m.value for m in at.tabs[7].markdown]
    assert any("No watchlist tickers yet" in t for t in texts)
