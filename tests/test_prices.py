import logging
from datetime import date

import pandas as pd

from desk.fetch import prices
from tests.helpers import FakeResponse, FakeSession


def _multi_frame():
    idx = pd.to_datetime(["2026-11-23", "2026-11-24"])
    cols = pd.MultiIndex.from_product([["AAA", "BBB"], ["Open", "Close"]])
    data = [[10, 11, None, None], [12, 13, None, None]]
    return pd.DataFrame(data, index=idx, columns=cols)


def test_providers_conform_to_price_provider_protocol():
    assert isinstance(prices.fetch_yfinance, prices.PriceProvider)
    assert isinstance(prices.fetch_stooq, prices.PriceProvider)


def test_frame_to_rows_multiindex():
    rows, failed = prices.frame_to_rows(_multi_frame(), ["AAA", "BBB", "CCC"], "yfinance")
    assert rows == [
        {"ticker": "AAA", "date": "2026-11-23", "open": 10.0, "close": 11.0, "adj_close": None, "source": "yfinance"},
        {"ticker": "AAA", "date": "2026-11-24", "open": 12.0, "close": 13.0, "adj_close": None, "source": "yfinance"},
    ]
    assert failed == ["BBB", "CCC"]


def test_frame_to_rows_extracts_adjusted_close():
    idx = pd.to_datetime(["2026-11-23"])
    df = pd.DataFrame([[10.0, 11.0, 10.5]], index=idx, columns=["Open", "Close", "Adj Close"])  # single ticker
    rows, failed = prices.frame_to_rows(df, ["AAA"], "yfinance")
    assert rows == [{"ticker": "AAA", "date": "2026-11-23", "open": 10.0, "close": 11.0,
                     "adj_close": 10.5, "source": "yfinance"}]
    assert failed == []


def test_fetch_yfinance_returns_rows_for_the_requested_ticker(monkeypatch):
    def fake_batch(tickers, start, end):
        assert tickers == ["AAA"]
        return [{"ticker": "AAA", "date": "2026-11-24", "open": 1.0, "close": 2.0,
                "adj_close": None, "source": "yfinance"}], []

    monkeypatch.setattr(prices, "_fetch_yfinance_batch", fake_batch)
    rows = prices.fetch_yfinance("AAA", date(2026, 11, 20), date(2026, 11, 24))
    assert rows == [{"ticker": "AAA", "date": "2026-11-24", "open": 1.0, "close": 2.0,
                     "adj_close": None, "source": "yfinance"}]


def test_fetch_yfinance_returns_empty_when_ticker_failed(monkeypatch):
    monkeypatch.setattr(prices, "_fetch_yfinance_batch", lambda tickers, start, end: ([], ["AAA"]))
    assert prices.fetch_yfinance("AAA", date(2026, 11, 20), date(2026, 11, 24)) == []


def test_stooq_parses_csv():
    csv_text = "Date,Open,High,Low,Close,Volume\n2026-11-24,20,21,19,20.5,1000\n"
    session = FakeSession({prices.STOOQ_URL: FakeResponse(text=csv_text)})
    rows = prices.fetch_stooq("BBB", date(2026, 11, 20), date(2026, 11, 24), session=session)
    assert rows == [{"ticker": "BBB", "date": "2026-11-24", "open": 20.0, "close": 20.5,
                     "adj_close": None, "source": "stooq"}]
    assert session.calls[0][1]["s"] == "bbb.us"


def test_stooq_no_data():
    session = FakeSession({prices.STOOQ_URL: FakeResponse(text="No data")})
    assert prices.fetch_stooq("BBB", date(2026, 11, 20), date(2026, 11, 24), session=session) == []


def test_fetch_prices_uses_fallback_then_reports_failures():
    def primary(tickers, start, end):
        return [{"ticker": "AAA", "date": "2026-11-24", "open": 1.0, "close": 2.0, "source": "yfinance"}], ["BBB", "CCC"]

    def fallback(ticker, start, end):
        if ticker == "BBB":
            return [{"ticker": "BBB", "date": "2026-11-24", "open": 3.0, "close": 4.0, "source": "stooq"}]
        raise RuntimeError("down")

    rows, failed = prices.fetch_prices(["AAA", "BBB", "CCC"], date(2026, 11, 24), date(2026, 11, 24),
                                       primary=primary, fallback=fallback)
    assert {r["ticker"] for r in rows} == {"AAA", "BBB"}
    assert failed == ["CCC"]


def test_fetch_prices_primary_crash_falls_back_for_all():
    def primary(tickers, start, end):
        raise RuntimeError("yfinance broke")

    rows, failed = prices.fetch_prices(["AAA"], date(2026, 11, 24), date(2026, 11, 24),
                                       primary=primary, fallback=lambda t, s, e: [])
    assert rows == [] and failed == ["AAA"]


def test_primary_crash_logs_exception_type_only(caplog):
    def primary(tickers, start, end):
        raise RuntimeError("yfinance broke")

    with caplog.at_level(logging.WARNING, logger="desk.fetch.prices"):
        prices.fetch_prices(["AAA"], date(2026, 11, 24), date(2026, 11, 24),
                            primary=primary, fallback=lambda t, s, e: [])
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("RuntimeError" in r.getMessage() for r in warnings)
    assert "yfinance broke" not in caplog.text


def test_price_history_sorts_ascending_and_filters_ticker():
    def primary(ticker, start, end):
        return [
            {"ticker": "AAA", "date": "2026-11-25", "open": 3.0, "close": 3.5, "adj_close": None, "source": "yfinance"},
            {"ticker": "AAA", "date": "2026-11-23", "open": 1.0, "close": 1.5, "adj_close": None, "source": "yfinance"},
            {"ticker": "BBB", "date": "2026-11-24", "open": 9.0, "close": 9.5, "adj_close": None, "source": "yfinance"},
        ]

    rows = prices.price_history("AAA", days=10, primary=primary, fallback=lambda t, s, e: [])
    assert [r["date"] for r in rows] == ["2026-11-23", "2026-11-25"]
    assert all(r["ticker"] == "AAA" for r in rows)


def test_price_history_never_raises_on_total_failure():
    def primary(ticker, start, end):
        raise RuntimeError("down")

    assert prices.price_history("AAA", primary=primary, fallback=lambda t, s, e: (_ for _ in ()).throw(RuntimeError("down"))) == []


def test_fallback_crash_logs_ticker_and_exception_type_only(caplog):
    def primary(tickers, start, end):
        return [], ["CCC"]

    def fallback(ticker, start, end):
        raise RuntimeError("down")

    with caplog.at_level(logging.WARNING, logger="desk.fetch.prices"):
        rows, failed = prices.fetch_prices(["CCC"], date(2026, 11, 24), date(2026, 11, 24),
                                           primary=primary, fallback=fallback)
    assert failed == ["CCC"]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("CCC" in r.getMessage() and "RuntimeError" in r.getMessage() for r in warnings)
    assert "down" not in caplog.text


def _split_frame(rows):
    idx = pd.to_datetime([d for d, *_ in rows])
    return pd.DataFrame([r[1:] for r in rows], index=idx, columns=["Open", "Close", "Stock Splits"])


def test_frame_to_rows_carries_splits():
    df = _split_frame([("2026-11-23", 10.0, 10.0, 0.0), ("2026-11-24", 10.0, 10.0, 10.0)])
    rows, _ = prices.frame_to_rows(df, ["AAA"], "yfinance")
    assert [r["split_ratio"] for r in rows] == [None, 10.0]


def test_split_on_a_day_without_a_price_moves_to_the_next_priced_day():
    df = _split_frame([("2026-11-23", 10.0, 10.0, 0.0), ("2026-11-24", None, None, 10.0),
                       ("2026-11-25", 10.0, 10.0, 0.0)])
    rows, _ = prices.frame_to_rows(df, ["AAA"], "yfinance")
    assert [(r["date"], r["split_ratio"]) for r in rows] == [("2026-11-23", None), ("2026-11-25", 10.0)]


def test_split_with_no_priced_day_after_it_leaves_the_rows_unchecked():
    df = _split_frame([("2026-11-23", 10.0, 10.0, 0.0), ("2026-11-24", None, None, 10.0)])
    rows, _ = prices.frame_to_rows(df, ["AAA"], "yfinance")
    assert len(rows) == 1 and "split_ratio" not in rows[0]


def test_split_on_a_zero_price_day_moves_to_the_next_priced_day():
    df = _split_frame([("2026-11-23", 10.0, 10.0, 0.0), ("2026-11-24", 0.0, 0.0, 10.0), ("2026-11-25", 10.0, 10.0, 0.0)])
    rows, _ = prices.frame_to_rows(df, ["AAA"], "yfinance")
    assert [(r["date"], r["split_ratio"]) for r in rows] == [("2026-11-23", None), ("2026-11-25", 10.0)]
