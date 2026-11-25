import pytest

from desk.ui.pages import watchlist_page as w


def test_fundamentals_rows_formats_known_metrics_in_order():
    rows = w.fundamentals_rows({
        "net_income": {"value": 20_000_000, "period_end": "2026-09-30", "form": "10-Q"},
        "revenue": {"value": 1_200_000_000, "period_end": "2026-09-30", "form": "10-Q"},
    })
    assert rows == [("Revenue", "$1.2B", "10-Q, period ending 2026-09-30"),
                    ("Net income", "$20M", "10-Q, period ending 2026-09-30")]


def test_thirty_day_change():
    assert w.thirty_day_change([{"close": 100.0}, {"close": 110.0}]) == pytest.approx(0.10)
    assert w.thirty_day_change([{"close": 100.0}]) is None
