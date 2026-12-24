import pytest

from desk.models import baselines


def test_historical_average_return():
    assert baselines.historical_average_return([0.1, 0.2, 0.3]) == pytest.approx(0.2)
    assert baselines.historical_average_return([]) is None


def test_predict_expanding_mean_only_uses_strictly_earlier_dates():
    rows = [
        {"date": "2026-01-01", "label_excess_return": 0.10},
        {"date": "2026-01-02", "label_excess_return": 0.20},
        {"date": "2026-01-03", "label_excess_return": 0.30},
    ]
    out = {r["date"]: r["predicted_label"] for r in baselines.predict_expanding_mean(rows)}

    assert out["2026-01-01"] is None  # no prior history at all
    assert out["2026-01-02"] == pytest.approx(0.10)  # mean of day 1 only
    assert out["2026-01-03"] == pytest.approx(0.15)  # mean of days 1-2


def test_predict_expanding_mean_pools_same_date_across_tickers():
    rows = [
        {"date": "2026-01-01", "ticker": "AAPL", "label_excess_return": 0.10},
        {"date": "2026-01-01", "ticker": "MSFT", "label_excess_return": 0.30},
        {"date": "2026-01-02", "ticker": "AAPL", "label_excess_return": 0.0},
    ]
    out = baselines.predict_expanding_mean(rows)
    day_2 = next(r for r in out if r["date"] == "2026-01-02")
    assert day_2["predicted_label"] == pytest.approx(0.20)  # mean of both day-1 tickers


def test_predict_expanding_mean_does_not_mutate_input():
    rows = [{"date": "2026-01-01", "label_excess_return": 0.1}]
    baselines.predict_expanding_mean(rows)
    assert "predicted_label" not in rows[0]


def test_predict_expanding_mean_empty_input():
    assert baselines.predict_expanding_mean([]) == []
