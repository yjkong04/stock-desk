from datetime import datetime, timezone

import pytest

from desk import config, db
from desk.ui.pages import screening_page as s
from tests.helpers import fake_research_without_data, open_app

UTC = timezone.utc


def _paths(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")


# --- pure helper tests (no Streamlit) --------------------------------------
def test_default_ranges_only_uses_tickers_that_have_the_metric():
    rows = [{"ticker": "AAA", "net_margin": 0.10}, {"ticker": "BBB", "net_margin": 0.30},
            {"ticker": "CCC"}]
    ranges = s.default_ranges(rows, ["net_margin", "market_cap"])
    assert ranges == {"net_margin": (0.10, 0.30)}  # market_cap absent from every row


def test_filter_rows_untouched_filter_never_excludes_anyone():
    rows = [{"ticker": "AAA", "net_margin": 0.10}, {"ticker": "BBB"}]
    full = {"net_margin": (0.10, 0.10)}
    # selected == full -> untouched -> both rows kept, including the one missing the metric
    out = s.filter_rows(rows, {"net_margin": (0.10, 0.10)}, full)
    assert {r["ticker"] for r in out} == {"AAA", "BBB"}


def test_filter_rows_untouched_filter_survives_display_scale_round_trip():
    # Regression: 0.2221 * 100 / 100 != 0.2221 in real IEEE-754 arithmetic (confirmed on this
    # machine) -- the exact value a "pct"-kind slider would round-trip through
    # scale_to_display/scale_from_display if the user never touches it. An exact `==` check in
    # filter_rows would have wrongly treated this as a "narrowed" filter and dropped BBB, which
    # is missing the metric entirely, even though the user applied no filter at all.
    raw = 0.2221
    roundtripped = (raw * 100) / 100
    assert roundtripped != raw, "this test assumes the round trip is NOT bit-exact on this machine"

    rows = [{"ticker": "AAA", "momentum_63d": raw}, {"ticker": "BBB"}]
    full = {"momentum_63d": (raw, raw)}
    out = s.filter_rows(rows, {"momentum_63d": (roundtripped, roundtripped)}, full)
    assert {r["ticker"] for r in out} == {"AAA", "BBB"}


def test_filter_rows_narrowed_filter_excludes_tickers_missing_the_metric():
    rows = [{"ticker": "AAA", "net_margin": 0.10}, {"ticker": "BBB", "net_margin": 0.30},
            {"ticker": "CCC"}]
    full = {"net_margin": (0.10, 0.30)}
    narrowed = {"net_margin": (0.20, 0.30)}
    out = s.filter_rows(rows, narrowed, full)
    assert {r["ticker"] for r in out} == {"BBB"}  # AAA out of range, CCC missing -> excluded


def test_filter_rows_combines_multiple_filters():
    rows = [{"ticker": "AAA", "net_margin": 0.10, "market_cap": 5e9},
            {"ticker": "BBB", "net_margin": 0.30, "market_cap": 1e9}]
    full = {"net_margin": (0.10, 0.30), "market_cap": (1e9, 5e9)}
    narrowed = {"net_margin": (0.10, 0.30), "market_cap": (1e9, 2e9)}
    out = s.filter_rows(rows, narrowed, full)
    assert {r["ticker"] for r in out} == {"BBB"}


@pytest.mark.parametrize("kind,raw,display", [("money", 5e9, 5.0), ("pct", 0.25, 25.0), ("ratio", 1.5, 1.5)])
def test_scale_round_trip(kind, raw, display):
    assert s.scale_to_display(kind, raw) == pytest.approx(display)
    assert s.scale_from_display(kind, display) == pytest.approx(raw)


def test_format_value_missing_is_minus():
    from desk.ui.components import MINUS
    assert s.format_value("pct", None) == MINUS
    assert s.format_value("money", 5e9) == "$5.0B"


def test_slider_label_says_sp500_not_spy():
    labels = [label for _, label, _ in s.SLIDER_METRICS]
    assert any("S&P 500" in label for label in labels)
    assert not any("SPY" in label for label in labels)


def test_price_signals_stale_when_older_than_last_nyse_session(tmp_path):
    conn = db.connect(tmp_path / "desk.db")
    now = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "AAA", "name": "Alpha"}], now)
    db.upsert_universe_metrics(conn, [{
        "ticker": "AAA", "metric_key": "momentum_21d", "value": 0.01,
        "category": "quantitative_risk", "as_of": "2026-12-01",
        "source": "yfinance", "retrieved_at": "2026-12-01T00:00:00+00:00",
    }])
    assert s.price_signals_stale(conn, now) is not None


def test_price_signals_fresh_on_latest_session(tmp_path):
    from desk import market_calendar
    conn = db.connect(tmp_path / "desk.db")
    now = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
    session = market_calendar.last_completed_session(now)
    db.upsert_universe_candidates(conn, [{"ticker": "AAA", "name": "Alpha"}], now)
    db.upsert_universe_metrics(conn, [{
        "ticker": "AAA", "metric_key": "momentum_21d", "value": 0.01,
        "category": "quantitative_risk", "as_of": session.isoformat(),
        "source": "yfinance", "retrieved_at": now.isoformat(),
    }])
    assert s.price_signals_stale(conn, now) is None


def test_format_value_nan_and_inf_are_minus_not_literal_text():
    # Regression: `value not in (value,)` looks like a NaN check but CPython's tuple-membership
    # short-circuits on identity before `==`, so it never actually caught NaN -- a NaN/inf value
    # would have rendered as the literal string "nan"/"inf" instead of the MINUS placeholder.
    from desk.ui.components import MINUS
    assert s.format_value("pct", float("nan")) == MINUS
    assert s.format_value("money", float("nan")) == MINUS
    assert s.format_value("ratio", float("inf")) == MINUS
    assert s.format_value("ratio", float("-inf")) == MINUS


# --- AppTest page tests -----------------------------------------------------
def _seed_universe(conn, now):
    db.upsert_universe_candidates(conn, [{"ticker": "AAA", "name": "Alpha Co"},
                                         {"ticker": "BBB", "name": "Beta Co"}], now)
    db.upsert_universe_metrics(conn, [
        {"ticker": "AAA", "metric_key": "net_margin", "value": 0.10, "category": "profitability",
         "as_of": "2025-12-31", "source": "edgar", "retrieved_at": "2026-01-01T00:00:00+00:00"},
        {"ticker": "AAA", "metric_key": "market_cap", "value": 5e9, "category": "market_cap",
         "as_of": None, "source": "yfinance", "retrieved_at": "2026-01-01T00:00:00+00:00"},
        {"ticker": "BBB", "metric_key": "net_margin", "value": 0.30, "category": "profitability",
         "as_of": "2025-12-31", "source": "edgar", "retrieved_at": "2026-01-01T00:00:00+00:00"},
        # BBB has no market_cap row at all -- missing, not zero.
    ])


def test_screening_page_renders_with_seeded_universe(tmp_path, monkeypatch):
    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    _seed_universe(conn, now)
    run_id = db.create_universe_run(conn, "price", now)
    db.finish_universe_run(conn, run_id, "ok", None, now)
    conn.close()

    at = open_app("Screening")
    assert not at.exception

    texts = [m.value for m in at.markdown]
    assert any("Price signals last refreshed" in t for t in texts)
    table = at.dataframe[0].value  # a real pandas DataFrame, not just a truthy widget object
    assert "AAA" in table["Ticker"].tolist()


def test_screening_page_handles_empty_universe(tmp_path, monkeypatch):
    _paths(tmp_path, monkeypatch)
    db.connect(config.DB_PATH).close()

    at = open_app("Screening")
    assert not at.exception

    texts = [m.value for m in at.markdown]
    assert any("No candidate universe cached yet" in t for t in texts)


def test_screening_page_add_to_watchlist_button_and_full_watchlist_error(tmp_path, monkeypatch):
    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    _seed_universe(conn, now)
    # fill the watchlist to the cap so add_ticker raises
    for i in range(config.MAX_WATCHLIST):
        db.add_ticker(conn, f"T{chr(65 + i)}", now)
    conn.close()
    fake_research_without_data(monkeypatch)

    at = open_app("Screening")
    assert not at.exception

    add_buttons = [b for b in at.button if b.label == "Add to watchlist"]
    assert add_buttons
    add_buttons[0].click()
    at.run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("watchlist is full" in t for t in texts)
