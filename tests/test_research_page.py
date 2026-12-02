import pytest

from desk import metrics
from desk.ui.pages import research_page as r


def test_truncate_description_short_text_unchanged():
    assert r.truncate_description("Short description.") == "Short description."


def test_truncate_description_long_text_truncated_with_ellipsis():
    text = "x" * 400
    out = r.truncate_description(text, limit=300)
    assert len(out) == 301
    assert out.endswith("…")


def test_truncate_description_none_is_empty():
    assert r.truncate_description(None) == ""


def test_last_moving_average_returns_last_non_none_value():
    values = [float(i) for i in range(1, 60)]
    assert r.last_moving_average(values, 50) == pytest.approx(sum(values[9:59]) / 50)


def test_last_moving_average_not_enough_history():
    values = [1.0, 2.0, 3.0]
    assert r.last_moving_average(values, 50) is None


def _period(value, end):
    return {"value": value, "period_end": end, "form": "10-Q", "tag": "x", "start": "s"}


def test_apply_ttm_drops_incomplete_windows_and_sums_the_rest():
    periods = [_period(90, "2025-12-31"), _period(95, "2026-03-31"), _period(100, "2026-06-30"),
              _period(105, "2026-09-30"), _period(110, "2026-12-31")]
    ttm = r.apply_ttm(periods)
    assert [p["value"] for p in ttm] == [390, 410]
    assert [p["period_end"] for p in ttm] == ["2026-09-30", "2026-12-31"]


def test_apply_ttm_empty_when_fewer_than_four_periods():
    assert r.apply_ttm([_period(90, "2026-06-30"), _period(95, "2026-09-30")]) == []


def test_relative_return_vs_benchmark_aligns_on_ticker_dates():
    ticker_rows = [{"date": "2026-01-01", "close": 100.0}, {"date": "2026-01-02", "close": 110.0}]
    benchmark_rows = [{"date": "2025-12-31", "close": 50.0}, {"date": "2026-01-01", "close": 200.0},
                      {"date": "2026-01-02", "close": 220.0}]
    # ticker total return = 0.10, benchmark over the same dates = 220/200 - 1 = 0.10
    rel, used_adj = r.relative_return_vs_benchmark(ticker_rows, benchmark_rows)
    assert rel == pytest.approx(0.0)
    assert used_adj is False  # no adj_close on these fixtures -> falls back to raw close


def test_relative_return_vs_benchmark_insufficient_data_returns_none():
    assert r.relative_return_vs_benchmark([{"date": "2026-01-01", "close": 100.0}], []) == (None, False)
    assert r.relative_return_vs_benchmark([], [{"date": "2026-01-01", "close": 100.0}]) == (None, False)


def test_closes_for_return_prefers_adjusted_when_fully_available():
    rows = [{"date": "2026-01-01", "close": 100.0, "adj_close": 98.0},
            {"date": "2026-01-02", "close": 110.0, "adj_close": 108.0}]
    closes, used_adj = r.closes_for_return(rows)
    assert closes == [98.0, 108.0]
    assert used_adj is True


def test_closes_for_return_falls_back_when_any_adj_close_missing():
    rows = [{"date": "2026-01-01", "close": 100.0, "adj_close": 98.0},
            {"date": "2026-01-02", "close": 110.0, "adj_close": None}]
    closes, used_adj = r.closes_for_return(rows)
    assert closes == [100.0, 110.0]
    assert used_adj is False


def test_relative_return_vs_benchmark_marks_adjusted_when_both_series_have_it():
    ticker_rows = [{"date": "2026-01-01", "close": 100.0, "adj_close": 95.0},
                   {"date": "2026-01-02", "close": 110.0, "adj_close": 104.5}]
    benchmark_rows = [{"date": "2026-01-01", "close": 200.0, "adj_close": 198.0},
                      {"date": "2026-01-02", "close": 220.0, "adj_close": 217.8}]
    rel, used_adj = r.relative_return_vs_benchmark(ticker_rows, benchmark_rows)
    assert used_adj is True
    assert rel == pytest.approx(metrics.total_return([95.0, 104.5]) - metrics.total_return([198.0, 217.8]))


def test_format_ratio_value_percent_vs_multiple():
    assert r.format_ratio_value("net_margin", 0.15) == "+15.00%"
    assert r.format_ratio_value("price_to_sales", 2.5) == "2.50x"


class FakeEdgar:
    def search(self, query, limit=10):
        return []

    def fundamentals(self, ticker):
        return {key: periods[-1] for key, periods in self.history(ticker).items()}

    def history(self, ticker):
        return {
            "revenue": [{"value": 800_000.0, "period_end": "2025-09-30", "form": "10-Q", "tag": "Revenues"},
                       {"value": 900_000.0, "period_end": "2026-06-30", "form": "10-Q", "tag": "Revenues"},
                       {"value": 1_000_000.0, "period_end": "2026-09-30", "form": "10-Q", "tag": "Revenues"}],
            "net_income": [{"value": 100_000.0, "period_end": "2026-09-30", "form": "10-Q", "tag": "NetIncomeLoss"}],
        }


def _paths(tmp_path, monkeypatch):
    from desk import config
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")


def _fake_price_rows(ticker: str) -> list[dict]:
    if ticker == "NODATA":
        return []
    base = 100.0 if ticker != "SPY" else 400.0
    rows = []
    for i in range(60):
        rows.append({"ticker": ticker, "date": f"2026-09-{(i % 28) + 1:02d}", "open": base + i,
                    "close": base + i, "adj_close": base + i, "source": "fake"})
    return rows


def _fake_overview(ticker: str) -> dict:
    return {"name": "Fake Co", "sector": "Technology", "industry": "Software", "exchange": "NASDAQ",
            "market_cap": 5_000_000_000.0, "description": "A fake company for testing. " * 10}


def test_research_page_renders_for_valid_ticker_with_full_data(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    app = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app, default_timeout=30).run()
    assert not at.exception

    at.tabs[5].text_input[0].set_value("AAPL")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("Company overview" in t for t in texts)
    assert any("Trend" in t for t in texts)
    assert not any("Not enough historical data points" in t for t in texts)
    assert any("Revenue growth" in t for t in texts)
    assert any("Fake Co" in t for t in texts)


def test_research_page_handles_empty_price_history(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    app = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app, default_timeout=30).run()

    at.tabs[5].text_input[0].set_value("NODATA")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("No price data available for NODATA" in t for t in texts)


def test_research_page_rejects_invalid_ticker_without_crashing(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    app = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app, default_timeout=30).run()

    at.tabs[5].text_input[0].set_value("not a ticker!")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("look like a ticker" in t for t in texts)
