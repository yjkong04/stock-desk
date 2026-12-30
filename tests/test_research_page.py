from datetime import date, datetime, timezone

import pytest

from desk import clock, config, db, metrics
from desk.ui.pages import research_page as r
from tests.helpers import fake_research_without_data, open_app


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
    ticker_return, benchmark_return = metrics.total_return([95.0, 104.5]), metrics.total_return([198.0, 217.8])
    assert ticker_return is not None and benchmark_return is not None
    assert rel == pytest.approx(ticker_return - benchmark_return)


def test_format_ratio_value_percent_vs_multiple():
    assert r.format_ratio_value("net_margin", 0.15) == "15.00%"
    assert r.format_ratio_value("net_margin", -0.05) == "−5.00%"
    assert r.format_ratio_value("revenue_yoy_growth", 0.15) == "+15.00%"
    assert r.format_score_metric_value("volatility_21d_annualized", 0.1067) == "10.67%"
    assert r.format_score_metric_value("drawdown_from_recent_high", 0.0) == "0.00%"
    assert r.format_score_metric_value("momentum_21d", 0.05) == "+5.00%"
    assert r.format_ratio_value("price_to_sales", 2.5) == "2.50x"


def _fact(value, period_end):
    return {"value": value, "period_end": period_end, "form": "10-Q", "tag": "x"}


def test_extract_metrics_flattens_growth_ratios_and_signals():
    fundamentals = {
        "revenue": _fact(1_000_000.0, "2026-09-30"),
        "net_income": _fact(100_000.0, "2026-09-30"),
        "cash": _fact(500_000.0, "2026-09-30"),
        "long_term_debt": _fact(200_000.0, "2026-09-30"),
        "total_assets": _fact(2_000_000.0, "2026-09-30"),
        "total_liabilities": _fact(800_000.0, "2026-09-30"),
    }
    history = {
        "revenue": [_fact(800_000.0, "2025-09-30"), _fact(1_000_000.0, "2026-09-30")],
        "net_income": [_fact(80_000.0, "2025-09-30"), _fact(100_000.0, "2026-09-30")],
    }
    closes = [100.0 + i for i in range(60)]
    bench = [400.0 + i for i in range(60)]
    out = r.extract_metrics(fundamentals, fundamentals, history, 5_000_000.0, closes, bench)

    # Growth/ratio values pass through as bare numbers (not the {"value": ...} wrapper).
    assert out["revenue_yoy_growth"] == pytest.approx(0.25)
    assert out["net_income_yoy_growth"] == pytest.approx(0.25)
    assert out["price_to_sales"] == pytest.approx(5.0)
    assert out["net_margin"] == pytest.approx(0.1)
    assert out["cash_to_debt"] == pytest.approx(2.5)
    assert out["liabilities_to_assets"] == pytest.approx(0.4)
    # Signals are merged in flat, as desk/signals.py::compute already returns them.
    assert "momentum_21d" in out
    assert "relative_return_21d_vs_benchmark" in out


def test_extract_metrics_skips_signals_when_too_few_closes():
    fundamentals = {"revenue": _fact(1_000_000.0, "2026-09-30")}
    history: dict = {}
    out = r.extract_metrics(fundamentals, {}, history, None, [1.0, 2.0], None)
    assert "momentum_21d" not in out
    assert "revenue" not in out  # revenue alone without net_income/market_cap computes nothing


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
    # The filings in these tests have fixed dates, and the page leaves out old ones, so today is fixed too.
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))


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
    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    from datetime import datetime, timezone
    db.add_ticker(conn, "AAPL", datetime(2026, 1, 1, tzinfo=timezone.utc))
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    at = open_app("Research")
    assert not at.exception

    at.text_input[0].set_value("AAPL")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("Company overview" in t for t in texts)
    assert any("Trend" in t for t in texts)
    assert not any("Not enough historical data points" in t for t in texts)
    assert any("Revenue growth" in t for t in texts)
    assert any("Fake Co" in t for t in texts)
    assert any("Investment score" in t for t in texts)
    assert any("Growth" in t for t in texts)


def test_research_page_score_section_handles_missing_sector(tmp_path, monkeypatch):
    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    def _overview_no_sector(ticker):
        overview = dict(_fake_overview(ticker))
        overview["sector"] = None
        return overview

    monkeypatch.setattr(research_page, "_overview", _overview_no_sector)
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    at = open_app("Research")

    at.text_input[0].set_value("AAPL")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("Investment score" in t for t in texts)


def test_research_page_gives_no_overall_score_from_prices_alone(tmp_path, monkeypatch):
    """One category out of five used to become the whole score, out of 100."""
    from desk.ui.pages import research_page

    class PricesOnlyEdgar(FakeEdgar):
        def history(self, ticker):
            return {}

    _paths(tmp_path, monkeypatch)
    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(research_page, "_edgar_client", lambda: PricesOnlyEdgar())

    at = open_app("Research")
    at.text_input[0].set_value("AAPL")
    at.run()
    assert not at.exception
    page = " ".join(m.value for m in at.markdown)
    assert "Not enough data for an overall score: only 1 of 5 categories" in page
    assert "Out of 100" not in page
    assert "weight 100%" not in page
    assert any(e.label == "How quantitative & risk was scored" for e in at.expander)


def test_peer_metrics_skips_tickers_outside_focus_sector(tmp_path, monkeypatch):
    from desk import config, db
    from desk.ui.pages import research_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    from datetime import datetime, timezone
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db.add_ticker(conn, "AAPL", now)
    db.add_ticker(conn, "MSFT", now)  # same sector in the fake overview below
    db.add_ticker(conn, "XOM", now)   # different sector -- must be excluded

    def _overview(ticker):
        sector = "Energy" if ticker == "XOM" else "Technology"
        return {"name": ticker, "sector": sector, "industry": "x", "exchange": "NYSE",
                "market_cap": 1_000_000_000.0, "description": "x"}

    def _history(ticker):
        return {
            "revenue": [_fact(800_000.0, "2025-09-30"), _fact(1_000_000.0, "2026-09-30")],
            "net_income": [_fact(80_000.0, "2025-09-30"), _fact(100_000.0, "2026-09-30")],
        }

    monkeypatch.setattr(research_page, "_overview", _overview)
    monkeypatch.setattr(research_page, "_fundamentals_history", _history)
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))

    peers = research_page._peer_metrics(conn, "AAPL", "Technology", date(2026, 12, 1))
    conn.close()

    assert "MSFT" in peers
    assert "XOM" not in peers
    assert "AAPL" not in peers  # focus ticker itself is never its own peer


def _duration_fact(value, start, end):
    return {"value": value, "period_end": end, "form": "10-Q", "tag": "x", "start": start}


def test_peer_metrics_never_mixes_quarterly_and_annual_totals_in_growth_rate(tmp_path, monkeypatch):
    """Regression test: a peer's revenue history legitimately contains both ~91-day quarterly
    facts and a ~365-day full-fiscal-year total (10-K reporting Q4, which SEC filers don't file
    a standalone 10-Q for -- see edgar.quarterly_only's docstring). If _peer_metrics fed this raw
    history straight into extract_metrics/compute_growth_rates, the "one year ago" comparison
    could match the prior year's ANNUAL total instead of the nonexistent prior-year quarter,
    producing a wildly wrong growth rate. _peer_metrics must filter through quarterly_only()
    first, same as _fundamentals_section already does for the Valuation section."""
    from desk import config, db
    from desk.ui.pages import research_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    from datetime import datetime, timezone
    db.add_ticker(conn, "MSFT", datetime(2026, 1, 1, tzinfo=timezone.utc))

    mixed_history = {
        "revenue": [
            _duration_fact(90, "2025-01-01", "2025-03-31"),
            _duration_fact(95, "2025-04-01", "2025-06-30"),
            _duration_fact(100, "2025-07-01", "2025-09-30"),
            _duration_fact(400, "2024-10-01", "2025-09-30"),  # full fiscal year, ~365 days
            _duration_fact(105, "2025-10-01", "2025-12-31"),
        ],
    }

    def _overview(ticker):
        return {"name": ticker, "sector": "Technology", "industry": "x", "exchange": "NYSE",
                "market_cap": 1_000_000_000.0, "description": "x"}

    monkeypatch.setattr(research_page, "_overview", _overview)
    monkeypatch.setattr(research_page, "_fundamentals_history", lambda t: mixed_history)
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))

    peers = research_page._peer_metrics(conn, "AAPL", "Technology", date(2026, 12, 1))
    conn.close()

    # Correct (quarterly_only-filtered) comparison: latest quarter (105, 2025-12-31) has no
    # period within 45 days of one year earlier among the real quarters, so no growth rate
    # should be reported at all -- NOT the bogus 105/400-1 = -73.75% an unfiltered raw-history
    # comparison against the annual total would produce.
    assert "revenue_yoy_growth" not in peers.get("MSFT", {})


def test_peer_metrics_returns_empty_without_a_sector(tmp_path, monkeypatch):
    from desk import config, db
    from desk.ui.pages import research_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    from datetime import datetime, timezone
    db.add_ticker(conn, "MSFT", datetime(2026, 1, 1, tzinfo=timezone.utc))

    assert research_page._peer_metrics(conn, "AAPL", None, date(2026, 12, 1)) == {}
    assert research_page._peer_metrics(conn, "AAPL", "", date(2026, 12, 1)) == {}
    conn.close()


def test_research_page_handles_empty_price_history(tmp_path, monkeypatch):
    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    at = open_app("Research")

    at.text_input[0].set_value("NODATA")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("No price data available for NODATA" in t for t in texts)


def test_research_page_rejects_invalid_ticker_without_crashing(tmp_path, monkeypatch):
    from desk import config, db
    from desk.ui.pages import research_page, watchlist_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    conn.close()

    monkeypatch.setattr(research_page, "_overview", lambda t: _fake_overview(t))
    monkeypatch.setattr(research_page, "_price_history", lambda t: _fake_price_rows(t))
    monkeypatch.setattr(watchlist_page, "_edgar_client", lambda: FakeEdgar())
    monkeypatch.setattr(research_page, "_edgar_client", lambda: FakeEdgar())

    at = open_app("Research")

    at.text_input[0].set_value("not a ticker!")
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("look like a ticker" in t for t in texts)


# --- notes ---------------------------------------------------------------------
def _press(at, key):
    next(b for b in at.button if b.key == key).click()
    at.run()
    assert not at.exception


def _page_text(at):
    return " ".join(m.value for m in at.markdown)


@pytest.fixture
def conn():
    c = db.connect(config.DB_PATH)
    yield c
    c.close()


@pytest.fixture
def notes_page(conn, monkeypatch):
    """The Research page open on AAA, which already has saved notes."""
    fake_research_without_data(monkeypatch)
    db.add_ticker(conn, "AAA", clock.utcnow())
    db.save_research_notes(conn, "AAA", "First", clock.utcnow(), replacing="")
    return open_app("Research")


def test_notes_say_whether_they_are_saved(conn, notes_page):
    at = notes_page
    assert at.text_area(key="notes-AAA").value == "First" and "Saved." in _page_text(at)
    at.text_area(key="notes-AAA").set_value("Second").run()
    assert "Not saved yet." in _page_text(at)
    _press(at, "save-notes-AAA")
    assert "Saved." in _page_text(at) and "Not saved yet." not in _page_text(at)
    assert db.get_research_notes(conn, "AAA") == "Second"


def test_an_untouched_older_window_shows_newer_notes_instead_of_overwriting_them(conn, notes_page):
    db.save_research_notes(conn, "AAA", "Newer", clock.utcnow(), replacing="First")
    _press(notes_page, "save-notes-AAA")
    assert db.get_research_notes(conn, "AAA") == "Newer"
    assert notes_page.text_area(key="notes-AAA").value == "Newer"


@pytest.mark.parametrize("button, kept", [("notes-mine-AAA", "My draft"), ("notes-theirs-AAA", "Newer")])
def test_a_draft_that_clashes_with_newer_notes_asks_which_to_keep(conn, notes_page, button, kept):
    at = notes_page
    db.save_research_notes(conn, "AAA", "Newer", clock.utcnow(), replacing="First")
    at.text_area(key="notes-AAA").set_value("My draft")
    _press(at, "save-notes-AAA")
    assert db.get_research_notes(conn, "AAA") == "Newer"
    assert "changed in another window" in _page_text(at) and "Newer" in _page_text(at)
    assert at.text_area(key="notes-AAA").value == "My draft"
    _press(at, button)
    assert db.get_research_notes(conn, "AAA") == kept
    assert at.text_area(key="notes-AAA").value == kept
    assert "changed in another window" not in _page_text(at)


def test_a_rerun_does_not_resend_unchanged_notes(notes_page):
    # Resending would erase what is being typed in the browser while the page is still loading.
    notes_page.run()
    assert not notes_page.text_area(key="notes-AAA").proto.set_value


def test_notes_can_be_cleared(conn, notes_page):
    notes_page.text_area(key="notes-AAA").set_value("")
    _press(notes_page, "save-notes-AAA")
    assert db.get_research_notes(conn, "AAA") == "" and "No notes yet." in _page_text(notes_page)


def _years(first, second, year):
    """Two full years of a flow metric, the second ending on 30 September of `year`."""
    return [_duration_fact(value, f"{y - 1}-10-01", f"{y}-09-30") for y, value in ((year - 1, first), (year, second))]


def _open_research(tmp_path, monkeypatch, history: dict) -> str:
    """Everything the Research page shows for a company with these filings."""
    from desk.ui.pages import research_page

    _paths(tmp_path, monkeypatch)
    monkeypatch.setattr(research_page, "_overview", _fake_overview)
    monkeypatch.setattr(research_page, "_price_history", _fake_price_rows)
    monkeypatch.setattr(research_page, "_fundamentals_history", lambda t: history)
    at = open_app("Research")
    at.text_input[0].set_value("AAPL")
    at.run()
    assert not at.exception
    return " ".join(m.value for m in at.markdown)


def test_old_filings_are_shown_but_not_used_for_ratios_or_the_score(tmp_path, monkeypatch):
    # A company whose filings stop in 2023 used to get price multiples against today's market cap, and a score.
    page = _open_research(tmp_path, monkeypatch, {"revenue": _years(8e8, 1e9, 2023), "net_income": _years(8e7, 1e8, 2023)})
    for label in ("Price/Sales", "Price/Earnings", "Net margin", "Revenue growth"):
        assert label not in page
    assert "only 1 of 5 categories" in page  # the prices
    assert "Trend" in page and "2023-09-30" in page  # what was reported is still there
    assert "more than 240 days old: Revenue (2023-09-30), Net income (2023-09-30)." in page
    assert "don't cover a full year" not in page  # they do, so that isn't the reason


def test_one_old_figure_only_removes_the_ratios_that_need_it(tmp_path, monkeypatch):
    page = _open_research(tmp_path, monkeypatch, {
        "revenue": _years(8e8, 1e9, 2026), "net_income": _years(8e7, 1e8, 2026),
        "cash": [_fact(5e8, "2026-09-30")], "long_term_debt": [_fact(2e8, "2013-09-30")]})
    assert "Cash-to-debt" not in page
    assert "Price/Sales" in page and "Net margin" in page
    assert "more than 240 days old: Long-term debt (2013-09-30)." in page


def test_recent_filings_get_no_note_about_old_figures(tmp_path, monkeypatch):
    page = _open_research(tmp_path, monkeypatch, {"revenue": _years(8e8, 1e9, 2026), "net_income": _years(8e7, 1e8, 2026)})
    assert "Price/Sales" in page
    assert "days old" not in page


def test_peers_are_not_compared_on_old_filings(tmp_path, monkeypatch):
    from desk.ui.pages import research_page

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    db.add_ticker(conn, "MSFT", datetime(2026, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(research_page, "_overview", _fake_overview)
    monkeypatch.setattr(research_page, "_price_history", _fake_price_rows)
    monkeypatch.setattr(research_page, "_fundamentals_history", lambda t: {
        "revenue": _years(8e8, 1e9, 2023), "net_income": _years(8e7, 1e8, 2026)})
    peer = research_page._peer_metrics(conn, "AAPL", "Technology", date(2026, 12, 1))["MSFT"]
    conn.close()
    assert "price_to_sales" not in peer and "revenue_yoy_growth" not in peer
    assert "price_to_earnings" in peer and "net_income_yoy_growth" in peer
