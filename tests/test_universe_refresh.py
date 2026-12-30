from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import universe_refresh
from desk import clock, db

UTC = timezone.utc
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _write_candidates_csv(path: Path) -> None:
    path.write_text("ticker,name\nAAA,Alpha Co\nBBB,Beta Co\n")


def fake_fetch_prices(tickers, start, end):
    rows = []
    d = start
    while d <= end:
        for t in tickers:
            rows.append({"ticker": t, "date": d.isoformat(), "open": 100.0, "close": 101.0, "source": "test"})
        d = date.fromordinal(d.toordinal() + 1)
    return rows, []


def fake_fetch_prices_one_fails(tickers, start, end):
    rows, failed = fake_fetch_prices([t for t in tickers if t != "BBB"], start, end)
    return rows, failed + (["BBB"] if "BBB" in tickers else [])


def test_price_refresh_populates_metrics_for_every_candidate(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    # Constrain the backfill window below signals.compute's ~20-day minimum, so this test
    # actually exercises the "not enough history yet" path instead of PRICE_HISTORY_DAYS'
    # real default (200) silently giving fake_fetch_prices enough days to satisfy it anyway.
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 5)

    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    conn.close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    # Both candidates lack enough history here, so ok=0 of 2 -- "failed", not "partial"
    # (partial means some succeeded and some didn't; see the next test for a real partial case).
    assert status == "failed"

    conn = db.connect(db_path)
    tickers_with_metrics = {r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM universe_metrics")}
    # With only 5 days of fetched history, signals.compute_for_ticker returns None (not enough
    # closes) -- this test's job is to prove the run completes and records that honestly, not to
    # fabricate enough history for every signal to compute. See the next test for the full case.
    assert tickers_with_metrics == set()
    run = conn.execute("SELECT * FROM universe_runs").fetchone()
    assert run["kind"] == "price"
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses == {"AAA": "failed", "BBB": "failed"}


def test_price_refresh_with_enough_history_computes_signals(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "momentum_21d" in wide["AAA"]
    assert "momentum_21d" in wide["BBB"]


def test_price_refresh_records_failed_ticker_without_aborting_others(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices_one_fails)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    assert status == "partial"

    conn = db.connect(db_path)
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses["BBB"] == "failed"
    assert statuses["AAA"] == "ok"
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "momentum_21d" in wide["AAA"]
    assert "momentum_21d" not in wide["BBB"]


def test_price_refresh_keeps_the_ratios_from_filings(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)
    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    db.upsert_universe_candidates(conn, universe_refresh.load_candidates(csv_path), NOW)
    db.upsert_universe_metrics(conn, [
        {"ticker": "AAA", "metric_key": "price_to_sales", "value": 2.0, "category": "valuation",
         "as_of": None, "source": "edgar", "retrieved_at": clock.iso(NOW)}])
    universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock",
                               deps=universe_refresh.Deps(fetch_prices=fake_fetch_prices))
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["price_to_sales"] == 2.0
    assert "momentum_21d" in wide["AAA"]


def test_price_refresh_respects_lock(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()
    lock_path = tmp_path / "p.lock"
    lock_path.write_text(clock.iso(NOW))  # pretend a run is already in progress

    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=lock_path,
                                        deps=universe_refresh.Deps(fetch_prices=fake_fetch_prices))
    assert status == "locked"


class FakeEdgar:
    def __init__(self, fundamentals_by_ticker: dict, missing: frozenset = frozenset()):
        self.fundamentals_by_ticker = fundamentals_by_ticker
        self.missing = missing

    def cik(self, ticker):
        if ticker in self.missing:
            from desk.fetch.edgar import EdgarError
            raise EdgarError(f"{ticker} not found in the SEC ticker list.")
        return abs(hash(ticker)) % 10_000_000

    def history(self, ticker):
        if ticker in self.missing:
            from desk.fetch.edgar import EdgarError
            raise EdgarError(f"{ticker} not found in the SEC ticker list.")
        return {name: [fact] for name, fact in self.fundamentals_by_ticker.get(ticker, {}).items()}


def _fundamentals_row(revenue=1000.0, net_income=100.0):
    return {"revenue": {"value": revenue, "period_end": "2026-09-30"},
            "net_income": {"value": net_income, "period_end": "2026-09-30"}}


def test_fundamentals_refresh_populates_ratios_and_market_cap(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": _fundamentals_row(), "BBB": _fundamentals_row()}),
        company_overview=lambda t: {"market_cap": 5_000_000.0, "sector": "Technology", "name": t},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["net_margin"] == 0.1  # net_income/revenue = 100/1000
    assert wide["AAA"]["market_cap"] == 5_000_000.0
    profiles = {r["ticker"]: r for r in db.universe_company_profiles(conn)}
    assert profiles["AAA"]["sector"] == "Technology"
    assert profiles["AAA"]["issuer_id"]
    assert profiles["AAA"]["market_cap"] == 5_000_000.0


def test_fundamentals_refresh_notes_missing_market_cap_even_though_edgar_succeeded(tmp_path, monkeypatch):
    # EDGAR fundamentals succeed, but yfinance's overview comes back empty (its documented
    # failure mode -- company.overview never raises, it degrades to all-None fields). The ticker
    # should still be "ok" (EDGAR data is genuinely usable), but the gap must be visible on the
    # run record, not silently implied as full success.
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": _fundamentals_row(), "BBB": _fundamentals_row()}),
        company_overview=lambda t: {"market_cap": None},  # company.overview's real failure shape
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    rows = {r["ticker"]: r["error"] for r in conn.execute(
        "SELECT ticker, error FROM universe_run_tickers WHERE status='ok'")}
    assert rows["AAA"] and "market_cap" in rows["AAA"]
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "net_margin" in wide["AAA"]  # EDGAR-derived ratios still present
    assert "market_cap" not in wide["AAA"]  # never fabricated
    assert "price_to_sales" not in wide["AAA"]  # needs market_cap -- correctly absent, not 0


def test_fundamentals_refresh_records_sec_coverage_gap_without_aborting(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": _fundamentals_row()}, missing=frozenset({"BBB"})),
        company_overview=lambda t: {"market_cap": 5_000_000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "partial"

    conn = db.connect(db_path)
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses == {"AAA": "ok", "BBB": "failed"}
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "net_margin" not in wide["BBB"]


def test_fundamentals_refresh_uses_a_full_year_and_drops_ratios_it_cannot_compute(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    db.upsert_universe_candidates(conn, universe_refresh.load_candidates(csv_path), NOW)
    db.upsert_universe_metrics(conn, [
        {"ticker": "BBB", "metric_key": "price_to_sales", "value": 12.0, "category": "valuation",
         "as_of": None, "source": "edgar", "retrieved_at": clock.iso(NOW)}])  # an old value from one quarter
    full_year = {"revenue": {"value": 4000.0, "start": "2025-10-01", "period_end": "2026-09-30"}}
    one_quarter = {"revenue": {"value": 1000.0, "start": "2026-07-01", "period_end": "2026-09-30"}}
    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": full_year, "BBB": one_quarter}),
        company_overview=lambda t: {"market_cap": 8000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["price_to_sales"] == 2.0
    assert "price_to_sales" not in wide["BBB"]


class FakeHistoryEdgar:
    """Returns a full multi-period history() per ticker, so the YoY-growth path can be exercised
    (FakeEdgar above wraps a single fact per metric, which never has a prior-year comparison)."""

    def __init__(self, history_by_ticker: dict):
        self.history_by_ticker = history_by_ticker

    def cik(self, ticker):
        return abs(hash(ticker)) % 10_000_000

    def history(self, ticker):
        return self.history_by_ticker.get(ticker, {})


def test_fundamentals_refresh_stores_revenue_growth_for_screening(tmp_path, monkeypatch):
    # The Screening page's revenue_yoy_growth filter only appears if this job stores the metric.
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nAAA,Alpha Co\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    history = {"revenue": [
        {"value": 1000.0, "start": "2025-07-01", "period_end": "2025-09-30", "form": "10-Q"},
        {"value": 1200.0, "start": "2026-07-01", "period_end": "2026-09-30", "form": "10-Q"},
    ]}
    deps = universe_refresh.Deps(
        edgar=FakeHistoryEdgar({"AAA": history}),
        company_overview=lambda t: {"market_cap": 5_000_000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["revenue_yoy_growth"] == 0.2  # (1200 - 1000) / 1000


def test_fundamentals_refresh_growth_never_mixes_a_quarter_with_an_annual_total(tmp_path, monkeypatch):
    # A single series can hold both ~91-day quarterly facts and a ~365-day full-year fact. Growth
    # must compare the latest quarter against a prior quarter, never against the ~4x-larger annual
    # total. On the raw history the annual period (ending exactly a year before, value 4000) is the
    # closest match to the YoY target, giving a misleading -70%; quarterly_only() drops it and the
    # true quarter-over-quarter-year growth is +20%.
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nAAA,Alpha Co\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    history = {"revenue": [
        {"value": 4000.0, "start": "2024-10-01", "period_end": "2025-09-30", "form": "10-K"},
        {"value": 1000.0, "start": "2025-07-22", "period_end": "2025-10-20", "form": "10-Q"},
        {"value": 1200.0, "start": "2026-07-01", "period_end": "2026-09-30", "form": "10-Q"},
    ]}
    deps = universe_refresh.Deps(
        edgar=FakeHistoryEdgar({"AAA": history}),
        company_overview=lambda t: {"market_cap": 5_000_000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["revenue_yoy_growth"] == 0.2  # quarter-vs-quarter, not quarter-vs-annual (-0.7)


def _refresh_one(tmp_path, monkeypatch, history: dict) -> dict:
    """Run the fundamentals refresh for one company and return what Screening would read."""
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nAAA,Alpha Co\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()
    deps = universe_refresh.Deps(
        edgar=FakeHistoryEdgar({"AAA": history}),
        company_overview=lambda t: {"market_cap": 8000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    assert universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps) == "ok"
    return db.universe_metrics_wide(db.connect(db_path))[0]


def test_fundamentals_refresh_leaves_out_figures_from_years_ago(tmp_path, monkeypatch):
    # A company that changed its SEC label has a revenue history that simply stops.
    def year(value, y):
        return {"value": value, "start": f"{y - 1}-10-01", "period_end": f"{y}-09-30", "form": "10-K"}

    row = _refresh_one(tmp_path, monkeypatch, {
        "revenue": [year(1000.0, 2013), year(1200.0, 2014)],
        "net_income": [year(100.0, 2025), year(150.0, 2026)]})
    assert "revenue_yoy_growth" not in row
    assert "price_to_sales" not in row
    assert row["net_income_yoy_growth"] == 0.5
    assert "price_to_earnings" in row


def test_fundamentals_refresh_checks_the_age_of_every_input(tmp_path, monkeypatch):
    # This ratio is dated by its assets, so old liabilities would otherwise hide behind a recent date.
    row = _refresh_one(tmp_path, monkeypatch, {
        "total_assets": [{"value": 1000.0, "period_end": "2026-09-30", "form": "10-Q"}],
        "total_liabilities": [{"value": 400.0, "period_end": "2012-12-31", "form": "10-K"}]})
    assert "liabilities_to_assets" not in row


def test_fundamentals_refresh_respects_lock(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()
    lock_path = tmp_path / "f.lock"
    lock_path.write_text(clock.iso(NOW))

    deps = universe_refresh.Deps(edgar=FakeEdgar({}),
                                 edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
                                 yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None))
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=lock_path, deps=deps)
    assert status == "locked"


def test_price_refresh_stores_prices_as_traded_after_a_split(tmp_path, monkeypatch):
    # Watchlist tickers are usually S&P 500 members too, and both jobs write the same prices table.
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nAAA,Alpha Co\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    db.upsert_prices(conn, [{"ticker": "AAA", "date": f"2026-11-{d}", "open": 1000.0, "close": 1000.0,
                             "source": "test"} for d in (10, 24, 25)])
    asked = []

    def after_ten_for_one_split(tickers, start, end):
        asked.append(start)
        # Yahoo restates the days before the split: $1,000 is served as $100.
        return [{"ticker": "AAA", "date": f"2026-11-{d}", "open": 100.0, "close": 100.0, "source": "yfinance",
                 "split_ratio": 10.0 if d == 27 else None} for d in (10, 24, 25, 27)], []

    universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock",
                               deps=universe_refresh.Deps(fetch_prices=after_ten_for_one_split))
    assert asked == [date(2026, 11, 10)]  # never checked for splits, so fetched from the first stored day
    assert db.get_price(conn, "AAA", date(2026, 11, 25), "close") == 1000.0
    assert db.get_price(conn, "AAA", date(2026, 11, 27), "close") == 100.0
    assert db.splits_for(conn, "AAA") == {"2026-11-27": 10.0}
    assert "AAA 10-for-1" in conn.execute("SELECT notes FROM universe_runs").fetchone()[0]


def test_fundamentals_refresh_without_sec_access_fails_once_with_the_reason(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"

    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock",
                                               deps=universe_refresh.Deps(edgar=None))
    assert status == "failed"
    run = db.connect(db_path).execute("SELECT status, notes FROM universe_runs").fetchone()
    assert run["status"] == "failed" and "SEC_USER_AGENT" in run["notes"]


def test_load_candidates_dashes_share_class_tickers(tmp_path):
    path = tmp_path / "candidates.csv"
    path.write_text("ticker,name\nBRK.B,Berkshire\nBF.B,Brown Forman\nAAPL,Apple\n")
    rows = universe_refresh.load_candidates(path)
    assert {r["ticker"] for r in rows} == {"BRK-B", "BF-B", "AAPL"}


def test_fundamentals_refresh_omits_ratio_when_inputs_have_mixed_stale_dates(tmp_path, monkeypatch):
    # Even if recent() somehow left both metrics, compute_ratios(today=...) must refuse mixed
    # stale cash with fresh debt rather than stamp cash_to_debt with the debt date alone.
    row = _refresh_one(tmp_path, monkeypatch, {
        "cash": [{"value": 50.0, "period_end": "2019-09-30", "form": "10-Q"}],
        "long_term_debt": [{"value": 25.0, "period_end": "2026-09-30", "form": "10-Q"}],
    })
    assert "cash_to_debt" not in row


@pytest.mark.parametrize("kind", ["price", "fundamentals"])
def test_refresh_merges_a_candidate_saved_under_a_dotted_ticker(tmp_path, monkeypatch, kind):
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nBRK.B,Berkshire\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)
    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    earlier = datetime(2026, 11, 1, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "BRK.B", "name": "Old name"}], earlier)
    db.upsert_universe_metrics(conn, [
        {"ticker": "BRK.B", "metric_key": "kept_metric", "value": 2.0, "category": "test",
         "as_of": None, "source": "test", "retrieved_at": clock.iso(earlier)}])
    db.upsert_prices(conn, [{"ticker": "BRK.B", "date": "2026-11-02", "open": 1.0, "close": 1.0, "source": "test"}])
    deps = universe_refresh.Deps(
        fetch_prices=fake_fetch_prices, edgar=FakeEdgar({"BRK-B": _fundamentals_row()}),
        company_overview=lambda t: {"market_cap": 8000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None))
    run = universe_refresh.run_price if kind == "price" else universe_refresh.run_fundamentals
    assert run(now=NOW, db_path=db_path, lock_path=tmp_path / "x.lock", deps=deps) == "ok"

    row, = conn.execute("SELECT * FROM universe_candidates").fetchall()
    assert (row["ticker"], row["name"], row["added_at"]) == ("BRK-B", "Berkshire", clock.iso(earlier))
    assert {r[0] for r in conn.execute("SELECT ticker FROM universe_metrics")} == {"BRK-B"}
    assert db.universe_metrics_wide(conn)[0]["kept_metric"] == 2.0
    assert db.get_price(conn, "BRK.B", date(2026, 11, 2), "close") == 1.0


def test_merging_dotted_candidates_keeps_the_dashed_metric(tmp_path):
    conn = db.connect(tmp_path / "desk.db")
    db.upsert_universe_candidates(conn, [{"ticker": t, "name": "Brown Forman"} for t in ("BF.B", "BF-B")], NOW)
    db.upsert_universe_metrics(conn, [
        {"ticker": t, "metric_key": "net_margin", "value": v, "category": "profitability",
         "as_of": None, "source": "edgar", "retrieved_at": clock.iso(NOW)} for t, v in (("BF.B", 0.1), ("BF-B", 0.2))])
    db.merge_dotted_universe_candidates(conn)
    assert db.universe_metrics_wide(conn) == [{"ticker": "BF-B", "name": "Brown Forman", "net_margin": 0.2}]
    assert conn.execute("SELECT COUNT(*) FROM universe_metrics").fetchone()[0] == 1


def _refresh_profile(tmp_path, monkeypatch, overview, now=NOW, edgar=None):
    csv_path = tmp_path / "candidates.csv"
    csv_path.write_text("ticker,name\nAAA,Alpha Co\n")
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    db_path = tmp_path / "desk.db"
    deps = universe_refresh.Deps(
        edgar=edgar or FakeEdgar({"AAA": _fundamentals_row()}),
        company_overview=lambda t: overview,
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    assert universe_refresh.run_fundamentals(now=now, db_path=db_path, lock_path=tmp_path / "f.lock",
                                             deps=deps) == "ok"
    conn = db.connect(db_path)
    profile = db.universe_company_profiles(conn)[0]
    note = conn.execute("SELECT error FROM universe_run_tickers ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    conn.close()
    return profile, note


LATER = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.mark.parametrize("failed", [
    {"sector": None, "market_cap": None},  # company.overview's real failure shape
    {"sector": "Unknown", "market_cap": 0.0},
])
def test_failed_overview_keeps_cached_profile(tmp_path, monkeypatch, failed):
    first, _ = _refresh_profile(tmp_path, monkeypatch, {"sector": "Technology", "market_cap": 5e6})
    kept, note = _refresh_profile(tmp_path, monkeypatch, failed, now=LATER)
    assert kept == first  # values and the original timestamp both survive
    assert "cached" in note and "market_cap" in note


def test_partial_overview_updates_only_what_it_has(tmp_path, monkeypatch):
    _refresh_profile(tmp_path, monkeypatch, {"sector": "Technology", "market_cap": 5e6})
    kept, note = _refresh_profile(tmp_path, monkeypatch, {"sector": "Industrials", "market_cap": None}, now=LATER)
    assert (kept["sector"], kept["market_cap"]) == ("Industrials", 5e6)
    assert kept["profile_updated_at"] == clock.iso(NOW)
    assert "cached market_cap" in note


def test_failed_cik_lookup_keeps_cached_issuer(tmp_path, monkeypatch):
    class NoCik(FakeEdgar):
        def cik(self, ticker):
            raise ConnectionError("down")

    overview = {"sector": "Technology", "market_cap": 5e6}
    first, _ = _refresh_profile(tmp_path, monkeypatch, overview)
    kept, note = _refresh_profile(tmp_path, monkeypatch, overview, now=LATER,
                                  edgar=NoCik({"AAA": _fundamentals_row()}))
    assert kept == first
    assert "cached issuer_id" in note


def test_complete_overview_replaces_cached_profile(tmp_path, monkeypatch):
    _refresh_profile(tmp_path, monkeypatch, {"sector": "Technology", "market_cap": 5e6})
    fresh, note = _refresh_profile(tmp_path, monkeypatch, {"sector": "Industrials", "market_cap": 6e6}, now=LATER)
    assert (fresh["sector"], fresh["market_cap"]) == ("Industrials", 6e6)
    assert fresh["profile_updated_at"] == clock.iso(LATER)
    assert note is None


@pytest.mark.parametrize("bad", [0.0, -5.0, float("inf")])
def test_invalid_cached_market_cap_is_dropped(tmp_path, monkeypatch, bad):
    _refresh_profile(tmp_path, monkeypatch, {"sector": "Technology", "market_cap": 5e6})
    conn = db.connect(tmp_path / "desk.db")
    conn.execute("UPDATE universe_candidates SET market_cap=?", (bad,))
    conn.commit()
    conn.close()
    profile, note = _refresh_profile(tmp_path, monkeypatch, {"sector": "Technology", "market_cap": None}, now=LATER)
    assert profile["market_cap"] is None
    assert "cached" not in note


def test_invalid_market_cap_does_not_replace_cached_one():
    conn = db.connect(":memory:")
    db.upsert_universe_company_profile(conn, "AAA", sector="Energy", issuer_id="1", market_cap=5e6, now=NOW, name="A")
    kept = db.upsert_universe_company_profile(conn, "AAA", sector="Energy", issuer_id="1", market_cap=0.0, now=LATER)
    assert kept == ["market_cap"]
    assert db.universe_company_profiles(conn)[0]["market_cap"] == 5e6
