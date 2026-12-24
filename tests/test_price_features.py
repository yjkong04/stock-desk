from datetime import date, timedelta

import pytest

from desk import db
from desk.features import price_features
from tests.helpers import seed_prices


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def _dated(closes: list[float]) -> list[dict]:
    start = date(2026, 1, 1)
    return [{"date": (start + timedelta(days=i)).isoformat(), "close": c} for i, c in enumerate(closes)]


def test_forward_return():
    closes = [100, 101, 102, 103, 104, 110]
    assert price_features.forward_return(closes, 0, 5) == pytest.approx(0.10)
    assert price_features.forward_return(closes, 4, 5) is None  # not enough future data yet
    assert price_features.forward_return(closes, -1, 5) is None
    assert price_features.forward_return([0, 5], 0, 1) is None  # zero starting price


def test_feature_label_rows_only_uses_past_prices_for_features():
    # 30 flat days then a jump on day 25 -- a row's features must not "see" the day-25 jump
    # when t is still before it, even though the jump sits inside the window passed in.
    ticker_closes = [100.0] * 25 + [150.0] * 5
    ticker_prices = _dated(ticker_closes)
    benchmark_prices = _dated([100.0] * 30)

    rows = price_features.feature_label_rows("AAPL", ticker_prices, benchmark_prices, horizon=5)

    row_at_19 = next(r for r in rows if r["date"] == ticker_prices[19]["date"])
    # day 19 is still inside the flat run -- momentum/z-score must read as flat, not foreshadow
    # the day-25 jump that sits later in the full `ticker_prices` list passed into the call.
    assert row_at_19.get("momentum_21d", 0) == pytest.approx(0.0)
    assert "zscore_vs_own_history" not in row_at_19 or row_at_19["zscore_vs_own_history"] == pytest.approx(0.0)


def test_feature_label_rows_label_is_excess_return_over_benchmark():
    ticker_closes = [100.0] * 20 + [110.0] * 10  # +10% on day 20
    bench_closes = [100.0] * 20 + [105.0] * 10   # +5% on day 20
    rows = price_features.feature_label_rows(
        "AAPL", _dated(ticker_closes), _dated(bench_closes), horizon=5,
    )
    row_at_19 = next(r for r in rows if r["date"] == _dated(ticker_closes)[19]["date"])
    assert row_at_19["label_excess_return"] == pytest.approx(0.10 - 0.05)


def test_feature_label_rows_skips_rows_without_enough_trailing_history():
    rows = price_features.feature_label_rows(
        "AAPL", _dated([100.0] * 10), _dated([100.0] * 10), horizon=1,
    )
    assert rows == []  # fewer than signals.compute()'s 20-day minimum


def test_feature_label_rows_skips_dates_missing_from_benchmark():
    ticker_prices = _dated([100.0] * 40)
    benchmark_prices = [p for i, p in enumerate(_dated([100.0] * 40)) if i != 25]  # gap on day 25
    rows = price_features.feature_label_rows("AAPL", ticker_prices, benchmark_prices, horizon=5)
    assert all(r["date"] != ticker_prices[25 - 5]["date"] for r in rows)  # would need day 25 as its label end


def test_build_dataset_pools_across_tickers(conn):
    from desk import config

    today = date(2026, 1, 1)
    for ticker in ("SPY", "AAPL", "MSFT"):
        seed_prices(conn, ticker, {today + timedelta(days=i): (100.0 + i, 100.0 + i) for i in range(30)})

    dataset = price_features.build_dataset(conn, ["AAPL", "MSFT", config.BENCHMARK], horizon=5)

    tickers_present = {r["ticker"] for r in dataset}
    assert tickers_present == {"AAPL", "MSFT"}  # benchmark itself is excluded as a training row
    assert all("label_excess_return" in r for r in dataset)


def test_build_dataset_empty_when_no_benchmark_prices(conn):
    assert price_features.build_dataset(conn, ["AAPL"], horizon=5) == []


def test_feature_label_rows_leaves_out_relative_return_when_a_benchmark_date_is_missing():
    ticker_prices = _dated([100.0 + i for i in range(50)])
    benchmark_prices = [p for i, p in enumerate(_dated([400.0 + i for i in range(50)])) if i != 20]
    rows = price_features.feature_label_rows("AAPL", ticker_prices, benchmark_prices, horizon=1)
    has_it = {r["date"]: "relative_return_21d_vs_benchmark" in r for r in rows}
    assert not has_it[ticker_prices[41]["date"]]  # its 21-day window starts on the missing day
    assert has_it[ticker_prices[42]["date"]]
    row = next(r for r in rows if r["date"] == ticker_prices[42]["date"])
    assert row["relative_return_21d_vs_benchmark"] == pytest.approx((142 / 121 - 1) - (442 / 421 - 1), abs=1e-4)
    assert row["label_end_date"] == ticker_prices[43]["date"]
