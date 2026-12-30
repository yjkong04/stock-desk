from datetime import date

from desk.fetch import bundle


class FakeEdgar:
    def filings(self, ticker, since):
        return ([{"form": "10-Q", "filed": "2026-11-20", "description": "", "url": "https://sec.example/q"}],
                [{"form": "4", "filed": "2026-11-21", "description": "", "url": "https://sec.example/4"}])

    def fundamentals(self, ticker):
        return {"revenue": {"value": 1, "period_end": "2026-09-30", "form": "10-Q", "tag": "Revenues",
                            "start": "2026-07-01"}}


def test_gather_collects_data_and_urls():
    td = bundle.gather("AAA", day=date(2026, 11, 24), filings_since=date(2026, 11, 17), news_since=date(2026, 11, 24),
                       recent_closes=[{"date": "2026-11-24", "close": 10.0}], edgar=FakeEdgar(),
                       news=lambda t, s, u: [{"headline": "h", "url": "https://news.example/1"}])
    assert td.missing == []
    assert td.urls == {"https://sec.example/q", "https://sec.example/4", "https://news.example/1"}
    assert td.data["fundamentals"]["revenue"]["value"] == 1
    assert td.data["fundamentals"]["revenue"]["as_of"] == "2026-09-30"
    assert td.data["fundamentals"]["revenue"]["period_type"] == "duration"
    assert td.data["as_of"] == "2026-11-24"


def test_gather_drops_stale_fundamentals_from_the_analyst_bundle():
    class StaleAndFresh:
        def filings(self, ticker, since):
            return [], []

        def history(self, ticker):
            return {
                "stockholders_equity": [
                    {"value": 10, "period_end": "2015-06-30", "form": "10-Q", "tag": "StockholdersEquity",
                     "start": None},
                ],
                "cash": [
                    {"value": 50, "period_end": "2026-09-30", "form": "10-Q", "tag": "CashAndCashEquivalentsAtCarryingValue",
                     "start": None},
                ],
            }

    td = bundle.gather("UNH", day=date(2026, 12, 30), filings_since=date(2026, 12, 1), news_since=date(2026, 12, 29),
                       recent_closes=[], edgar=StaleAndFresh(), news=lambda t, s, u: [])
    assert "stockholders_equity" not in td.data["fundamentals"]
    assert td.data["fundamentals"]["cash"]["value"] == 50
    assert td.data["fundamentals"]["cash"]["period_type"] == "instant"


def test_gather_records_missing_without_leaking_error_text():
    def broken_news(t, s, u):
        raise RuntimeError("401 for url https://finnhub.io/api?token=SECRET")

    td = bundle.gather("AAA", day=date(2026, 11, 24), filings_since=date(2026, 11, 17), news_since=date(2026, 11, 24),
                       recent_closes=[], edgar=None, news=broken_news)
    assert td.missing == ["SEC filings (not configured)", "fundamentals (not configured)", "news (RuntimeError)"]
    assert "SECRET" not in repr(td)


def test_parsed_insider_trades_reach_the_prompt_and_only_the_filing_link_is_citable():
    from desk import analyst
    from desk.fetch.edgar import Edgar
    from tests.test_edgar import FOLDER, _form4_session
    from tests.helpers import FakeResponse
    from tests.test_form4 import doc, txn

    client = Edgar("ua", session=_form4_session(FakeResponse(text=doc(txn()))))
    td = bundle.gather("AAPL", day=date(2026, 11, 24), filings_since=date(2026, 11, 17),
                       news_since=date(2026, 11, 24), recent_closes=[], edgar=client, news=lambda t, s, u: [])
    assert td.urls == {FOLDER.format(0) + "xslF345X05/form4.xml"}
    prompt = analyst.build_prompt("AAPL", td.data, {}, [], td.missing)
    for expected in ('"category": "open_market_sell"', '"shares": 1000.0', '"price": 50.25', "Example Jane"):
        assert expected in prompt
