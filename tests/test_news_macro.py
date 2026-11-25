from datetime import date

import pytest

from desk.fetch import macro, news
from tests.helpers import FakeResponse, FakeSession


def test_company_news_sorted_limited_and_trimmed():
    items = [
        {"datetime": 1764000000, "headline": "Older", "summary": "s", "source": "X", "url": "https://a.example/1"},
        {"datetime": 1764100000, "headline": "Newer", "summary": "y" * 1000, "source": "Y", "url": "https://a.example/2"},
        {"datetime": 1764200000, "headline": "No link", "summary": "", "source": "Z", "url": ""},
    ]
    s = FakeSession({news.FINNHUB_URL: FakeResponse(json_data=items)})
    out = news.company_news("AAA", date(2026, 11, 24), date(2026, 11, 25), "KEY", session=s, limit=2)
    assert [a["headline"] for a in out] == ["Newer", "Older"]
    assert len(out[0]["summary"]) == 600
    assert s.calls[0][1]["token"] == "KEY" and s.calls[0][1]["symbol"] == "AAA"


def test_company_news_needs_key():
    with pytest.raises(news.NewsError):
        news.company_news("AAA", date(2026, 11, 24), date(2026, 11, 25), "")


def test_fred_latest_skips_missing_values_and_reports_failures():
    s = FakeSession({macro.FRED_URL: FakeResponse(json_data={"observations": [
        {"date": "2026-11-24", "value": "4.20"}, {"date": "2026-11-21", "value": "."}]})})
    rows, failed = macro.fred_latest(["DGS10"], "KEY", session=s)
    assert rows == [{"series_id": "DGS10", "date": "2026-11-24", "value": 4.2}]
    assert failed == []
    bad = FakeSession({macro.FRED_URL: FakeResponse(status=500)})
    assert macro.fred_latest(["DGS10"], "KEY", session=bad) == ([], ["DGS10"])
    assert macro.fred_latest(["DGS10"], "") == ([], ["DGS10"])
