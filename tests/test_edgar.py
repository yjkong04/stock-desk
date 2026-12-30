from datetime import date

import pytest

from desk.fetch import edgar
from tests.helpers import FakeResponse, FakeSession
from tests.test_form4 import doc, txn

SUB = edgar.SUBMISSIONS_URL.format(cik=320193)
FACTS = edgar.FACTS_URL.format(cik=320193)


def _session():
    return FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}}),
        SUB: FakeResponse(json_data={"filings": {"recent": {
            "form": ["10-Q", "4", "10-K", "SC 13G"],
            "filingDate": ["2026-11-20", "2026-11-21", "2026-01-01", "2026-11-22"],
            "accessionNumber": ["0000320193-26-000100", "0000320193-26-000101", "0000320193-26-000001",
                                "0000320193-26-000102"],
            "primaryDocument": ["q.htm", "form4.xml", "k.htm", "g.htm"],
            "primaryDocDescription": ["10-Q", "FORM 4", "10-K", "SC 13G"],
        }}}),
        FACTS: FakeResponse(json_data={"facts": {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                {"val": 90, "end": "2026-06-30", "form": "10-Q", "filed": "2026-08-01"},
                {"val": 95, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"},
                {"val": 999, "end": "2026-12-31", "form": "8-K", "filed": "2026-11-21"},
            ]}},
            "NetIncomeLoss": {"units": {"USD": [{"val": 20, "end": "2026-09-30", "form": "10-Q"}]}},
        }}}),
    })


def test_requires_user_agent():
    with pytest.raises(edgar.EdgarError):
        edgar.Edgar("")


def test_filings_since_and_insider_split():
    s = _session()
    e = edgar.Edgar("test-agent test@example.com", session=s)
    filings, insider = e.filings("aapl", since=date(2026, 11, 15))
    assert [f["form"] for f in filings] == ["10-Q"]
    assert filings[0]["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000100/q.htm"
    assert [f["form"] for f in insider] == ["4"]
    assert all(call[2] == {"User-Agent": "test-agent test@example.com"} for call in s.calls)


def test_fundamentals_latest_periodic_value():
    e = edgar.Edgar("ua", session=_session())
    f = e.fundamentals("AAPL")
    assert f["revenue"] == {"value": 95, "period_end": "2026-09-30", "form": "10-Q",
                            "tag": "RevenueFromContractWithCustomerExcludingAssessedTax", "start": None}
    assert f["net_income"]["value"] == 20
    assert "cash" not in f


def _facts_session(us_gaap: dict):
    return FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}}),
        FACTS: FakeResponse(json_data={"facts": {"us-gaap": us_gaap}}),
    })


def test_fundamentals_prefers_quarter_over_year_to_date():
    rev = {"units": {"USD": [
        {"val": 300, "start": "2026-01-01", "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"},
        {"val": 100, "start": "2026-07-01", "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"},
    ]}}
    f = edgar.Edgar("ua", session=_facts_session({
        "RevenueFromContractWithCustomerExcludingAssessedTax": rev})).fundamentals("AAPL")
    assert f["revenue"]["value"] == 100
    assert f["revenue"]["start"] == "2026-07-01"


def test_fundamentals_picks_newest_tag_not_first_listed():
    old = {"units": {"USD": [{"val": 5, "end": "2018-12-31", "form": "10-K", "filed": "2019-02-01"}]}}
    new = {"units": {"USD": [{"val": 95, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"}]}}
    f = edgar.Edgar("ua", session=_facts_session({
        "Revenues": old, "RevenueFromContractWithCustomerExcludingAssessedTax": new})).fundamentals("AAPL")
    assert f["revenue"]["tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert f["revenue"]["value"] == 95


def test_unknown_ticker():
    with pytest.raises(edgar.EdgarError, match="not found"):
        edgar.Edgar("ua", session=_session()).cik("ZZZZ")


def test_history_returns_full_series_oldest_to_newest():
    e = edgar.Edgar("ua", session=_session())
    h = e.history("AAPL")
    # The fixture's 2026-12-31 entry is form="8-K", excluded like fundamentals() always has --
    # only 10-Q/10-K are periodic reports.
    assert [p["period_end"] for p in h["revenue"]] == ["2026-06-30", "2026-09-30"]
    assert [p["value"] for p in h["revenue"]] == [90, 95]
    assert h["net_income"] == [{"value": 20, "period_end": "2026-09-30", "form": "10-Q",
                                "tag": "NetIncomeLoss", "start": None}]
    assert "cash" not in h


def test_history_matches_fundamentals_latest_entry():
    e = edgar.Edgar("ua", session=_session())
    assert e.fundamentals("AAPL")["revenue"] == e.history("AAPL")["revenue"][-1]


def test_history_dedupes_quarter_over_year_to_date_per_end_date():
    rev = {"units": {"USD": [
        {"val": 300, "start": "2026-01-01", "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"},
        {"val": 100, "start": "2026-07-01", "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"},
    ]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "RevenueFromContractWithCustomerExcludingAssessedTax": rev})).history("AAPL")
    assert len(h["revenue"]) == 1
    assert h["revenue"][0]["value"] == 100
    assert h["revenue"][0]["start"] == "2026-07-01"


def test_history_merges_across_tags_for_a_switched_metric():
    old = {"units": {"USD": [{"val": 5, "end": "2018-12-31", "form": "10-K", "filed": "2019-02-01"}]}}
    new = {"units": {"USD": [{"val": 95, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"}]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "Revenues": old, "RevenueFromContractWithCustomerExcludingAssessedTax": new})).history("AAPL")
    assert [p["period_end"] for p in h["revenue"]] == ["2018-12-31", "2026-09-30"]
    assert [p["tag"] for p in h["revenue"]] == ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]


def test_history_prefers_newest_filed_when_both_tags_report_same_end_date():
    old = {"units": {"USD": [{"val": 5, "end": "2026-09-30", "form": "10-Q", "filed": "2019-02-01"}]}}
    new = {"units": {"USD": [{"val": 95, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-20"}]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "Revenues": old, "RevenueFromContractWithCustomerExcludingAssessedTax": new})).history("AAPL")
    assert len(h["revenue"]) == 1
    assert h["revenue"][0]["value"] == 95
    assert h["revenue"][0]["tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"


def _search_session():
    return FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
            "2": {"cik_str": 1018724, "ticker": "AMZN", "title": "AMAZON COM INC"},
        }),
    })


def test_search_ranks_exact_ticker_match_first():
    e = edgar.Edgar("ua", session=_search_session())
    results = e.search("aapl")
    assert results[0] == {"ticker": "AAPL", "name": "Apple Inc."}


def test_search_matches_company_name_substring():
    e = edgar.Edgar("ua", session=_search_session())
    results = e.search("alphabet")
    assert results == [{"ticker": "GOOGL", "name": "Alphabet Inc."}]


def test_search_empty_query_returns_nothing():
    assert edgar.Edgar("ua", session=_search_session()).search("   ") == []


def test_search_no_match():
    assert edgar.Edgar("ua", session=_search_session()).search("ZZZNOPE") == []


def _flow(value, start, end):
    return {"value": value, "period_end": end, "form": "10-Q", "tag": "x", "start": start}


def test_quarterly_only_drops_annual_totals_that_cause_a_sawtooth():
    # Three ~91-day quarters plus one ~365-day fiscal-year total (the pattern a 10-K reporting
    # Q4-via-full-year actually produces) -- the annual point is ~4x a quarter and must be
    # dropped so a trend chart doesn't show a misleading spike every fourth point.
    history = {"revenue": [
        _flow(90, "2025-10-01", "2025-12-31"),
        _flow(95, "2026-01-01", "2026-03-31"),
        _flow(100, "2026-04-01", "2026-06-30"),
        _flow(400, "2025-10-01", "2026-09-30"),  # full fiscal year, ~365 days
        _flow(105, "2026-07-01", "2026-09-30"),
    ]}
    result = edgar.quarterly_only(history)
    assert [p["value"] for p in result["revenue"]] == [90, 95, 100, 105]


def test_quarterly_only_falls_back_to_annual_when_fewer_than_two_quarters():
    history = {"revenue": [_flow(380, "2024-10-01", "2025-09-30"), _flow(400, "2025-10-01", "2026-09-30")]}
    result = edgar.quarterly_only(history)
    assert [p["value"] for p in result["revenue"]] == [380, 400]


def test_quarterly_only_passes_through_instant_balance_sheet_metrics_unfiltered():
    history = {"cash": [{"value": 50, "period_end": "2026-06-30", "form": "10-Q", "tag": "x", "start": None},
                        {"value": 55, "period_end": "2026-09-30", "form": "10-Q", "tag": "x", "start": None}]}
    assert edgar.quarterly_only(history) == history


def test_is_quarterly_period():
    assert edgar.is_quarterly_period(_flow(100, "2026-07-01", "2026-09-30")) is True
    assert edgar.is_quarterly_period(_flow(400, "2025-10-01", "2026-09-30")) is False
    assert edgar.is_quarterly_period({"period_end": "2026-09-30", "start": None}) is False


def test_fundamentals_includes_stockholders_equity_and_capex():
    f = edgar.Edgar("ua", session=_facts_session({
        "StockholdersEquity": {"units": {"USD": [
            {"val": 500, "end": "2026-09-30", "form": "10-Q"}]}},
        "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [
            {"val": 30, "start": "2026-07-01", "end": "2026-09-30", "form": "10-Q"}]}},
    })).fundamentals("AAPL")
    assert f["stockholders_equity"]["value"] == 500
    assert f["capital_expenditures"]["value"] == 30


FOLDER = "https://www.sec.gov/Archives/edgar/data/320193/00003201932600020{}/"


def _form4_session(*responses):
    """One Form 4 per response, linked the way the SEC links them: through the xsl viewer folder."""
    n = len(responses)
    routes = {
        edgar.TICKERS_URL: FakeResponse(json_data={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"}}),
        SUB: FakeResponse(json_data={"filings": {"recent": {
            "form": ["4"] * n, "filingDate": ["2026-11-21"] * n,
            "accessionNumber": [f"0000320193-26-00020{i}" for i in range(n)],
            "primaryDocument": ["xslF345X05/form4.xml"] * n, "primaryDocDescription": ["FORM 4"] * n}}}),
    }
    routes |= {FOLDER.format(i) + "form4.xml": r for i, r in enumerate(responses)}
    return FakeSession(routes)


def _insider(session):
    return edgar.Edgar("ua", session=session).filings("AAPL", since=date(2026, 11, 15))[1]


def test_form4_amounts_come_from_raw_xml_and_link_stays_readable():
    item, = _insider(_form4_session(FakeResponse(text=doc(txn()))))
    assert item["url"] == FOLDER.format(0) + "xslF345X05/form4.xml"
    assert item["amounts_parsed"] is True
    assert item["transactions"][0]["shares"] == 1000


def test_unreadable_form4_keeps_date_and_link_without_affecting_others():
    bad, missing, good = _insider(_form4_session(
        FakeResponse(text="garbage"), FakeResponse(status=404), FakeResponse(text=doc(txn()))))
    for i, item in enumerate((bad, missing)):
        assert item == {"form": "4", "filed": "2026-11-21", "description": "FORM 4", "amounts_parsed": False,
                        "url": FOLDER.format(i) + "xslF345X05/form4.xml"}
    assert good["amounts_parsed"] is True


@pytest.mark.parametrize("status", [403, 429])
def test_stops_asking_when_the_sec_refuses(status):
    s = _form4_session(FakeResponse(status=status), FakeResponse(text=doc(txn())))
    assert [i["amounts_parsed"] for i in _insider(s)] == [False, False]
    assert len(s.calls) == 3  # tickers, submissions, first Form 4


def test_form4_fetches_are_capped(monkeypatch):
    monkeypatch.setattr(edgar, "MAX_FORM4_FETCHES", 1)
    items = _insider(_form4_session(*[FakeResponse(text=doc(txn()))] * 2))
    assert [i["amounts_parsed"] for i in items] == [True, False]


def test_requests_are_spaced_out(monkeypatch):
    clock, sleeps = [100.0], []

    def sleep(s):
        sleeps.append(s)
        clock[0] += s

    monkeypatch.setattr(edgar, "MIN_REQUEST_INTERVAL_S", 0.2)
    monkeypatch.setattr(edgar.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(edgar.time, "sleep", sleep)
    _insider(_form4_session(FakeResponse(text=doc(txn()))))
    assert sleeps == pytest.approx([0.2, 0.2])  # 3 requests, 2 gaps


def test_trailing_year_adds_four_quarters_when_all_are_flow():
    quarters = [_flow(9, "2025-07-01", "2025-09-30"), _flow(10, "2025-10-01", "2025-12-31"),
                _flow(20, "2026-01-01", "2026-03-31"), _flow(30, "2026-04-01", "2026-06-30"),
                _flow(40, "2026-07-01", "2026-09-30")]
    year = edgar.trailing_year({"revenue": quarters})["revenue"]
    assert (year["value"], year["start"], year["period_end"]) == (100, "2025-10-01", "2026-09-30")


def test_trailing_year_fills_the_unfiled_fourth_quarter_from_the_full_year():
    """2025 was 10+20+30+40 = 100, but the 40 is only inside the full year. Three quarters of 2026 follow:
    100 + (11+22+33) - (10+20+30) = 106."""
    periods = [_flow(10, "2025-01-01", "2025-03-31"), _flow(20, "2025-04-01", "2025-06-30"),
               _flow(30, "2025-07-01", "2025-09-30"), _flow(100, "2025-01-01", "2025-12-31"),
               _flow(11, "2026-01-01", "2026-03-31"), _flow(22, "2026-04-01", "2026-06-30"),
               _flow(33, "2026-07-01", "2026-09-30")]
    assert edgar.trailing_year({"revenue": periods})["revenue"]["value"] == 106


def test_trailing_year_handles_year_to_date_cash_flow():
    """10-Qs report cash flow since the start of the year: 100 + 66 - 60 = 106."""
    periods = [_flow(10, "2025-01-01", "2025-03-31"), _flow(30, "2025-01-01", "2025-06-30"),
               _flow(60, "2025-01-01", "2025-09-30"), _flow(100, "2025-01-01", "2025-12-31"),
               _flow(11, "2026-01-01", "2026-03-31"), _flow(33, "2026-01-01", "2026-06-30"),
               _flow(66, "2026-01-01", "2026-09-30")]
    assert edgar.trailing_year({"operating_cash_flow": periods})["operating_cash_flow"]["value"] == 106


def test_trailing_year_right_after_the_annual_report_is_the_full_year():
    periods = [_flow(30, "2025-07-01", "2025-09-30"), _flow(100, "2025-01-01", "2025-12-31")]
    assert edgar.trailing_year({"revenue": periods})["revenue"]["value"] == 100


def test_trailing_year_accepts_52_and_53_week_years():
    periods = [_flow(25, "2024-09-29", "2024-12-28"), _flow(100, "2024-09-29", "2025-09-27"),
               _flow(28, "2025-09-28", "2025-12-27")]
    assert edgar.trailing_year({"revenue": periods})["revenue"]["value"] == 103


def test_trailing_year_never_guesses():
    gap = [_flow(10, "2025-01-01", "2025-03-31"), _flow(40, "2026-07-01", "2026-09-30")]
    no_comparison = [_flow(100, "2025-01-01", "2025-12-31"), _flow(11, "2026-01-01", "2026-03-31")]
    balance_sheet = [{"value": 5, "start": None, "period_end": "2026-09-30", "form": "10-Q", "tag": "x"}]
    assert edgar.trailing_year({"a": gap, "b": no_comparison, "c": balance_sheet, "d": []}) == {}


def test_trailing_year_stops_at_a_gap_before_a_few_days_long_period():
    """A company can report a stub period of a few days, for example around a merger."""
    periods = [_flow(30, "2025-01-01", "2025-03-31"), _flow(1, "2025-12-27", "2025-12-31")]
    assert edgar.trailing_year({"revenue": periods}) == {}


def _quarter(val, end, start, filed="2026-11-20"):
    return {"val": val, "start": start, "end": end, "form": "10-Q", "filed": filed}


@pytest.mark.parametrize("tag", ["RevenueFromContractWithCustomerIncludingAssessedTax",
                                 "RegulatedAndUnregulatedOperatingRevenue", "RevenuesNetOfInterestExpense"])
def test_history_uses_another_revenue_label_after_a_company_switches(tag):
    # JPMorgan, NextEra and others stopped using "Revenues" years ago. Without the newer label, their last
    # known revenue looks like today's.
    old = {"units": {"USD": [_quarter(5, "2018-09-30", "2018-07-01", "2018-11-01")]}}
    new = {"units": {"USD": [_quarter(95, "2026-09-30", "2026-07-01")]}}
    h = edgar.Edgar("ua", session=_facts_session({"Revenues": old, tag: new})).history("AAPL")
    assert [(p["period_end"], p["value"]) for p in h["revenue"]] == [("2018-09-30", 5), ("2026-09-30", 95)]


def test_history_other_revenue_labels_never_replace_a_main_one():
    # Same period, filed later: the backup label still loses, so figures that were right don't change.
    main = {"units": {"USD": [_quarter(100, "2026-09-30", "2026-07-01", "2026-11-01")]}}
    other = {"units": {"USD": [_quarter(80, "2026-09-30", "2026-07-01", "2026-12-01")]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "Revenues": main, "RevenueFromContractWithCustomerIncludingAssessedTax": other})).history("AAPL")
    assert [p["value"] for p in h["revenue"]] == [100]


def test_history_uses_backup_equity_after_abandoned_stockholders_equity_tag():
    # UNH-style: StockholdersEquity stops in 2015; the Including NCI tag carries current book value.
    old = {"units": {"USD": [{"val": 30, "end": "2015-06-30", "form": "10-Q", "filed": "2015-08-01"}]}}
    new = {"units": {"USD": [{"val": 95, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-01"}]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "StockholdersEquity": old,
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": new,
    })).history("AAPL")
    assert [(p["period_end"], p["value"], p["tag"]) for p in h["stockholders_equity"]] == [
        ("2015-06-30", 30, "StockholdersEquity"),
        ("2026-09-30", 95, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    ]


def test_history_uses_productive_assets_capex_after_ppe_tag_stops():
    # AMZN/NVDA/HD-style: PaymentsToAcquirePropertyPlantAndEquipment stops; ProductiveAssets continues.
    old = {"units": {"USD": [_quarter(5, "2017-03-31", "2017-01-01", "2017-05-01")]}}
    new = {"units": {"USD": [_quarter(40, "2026-09-30", "2026-07-01")]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "PaymentsToAcquirePropertyPlantAndEquipment": old,
        "PaymentsToAcquireProductiveAssets": new,
    })).history("AAPL")
    assert [(p["period_end"], p["value"]) for p in h["capital_expenditures"]] == [
        ("2017-03-31", 5), ("2026-09-30", 40)]


def test_history_uses_restricted_cash_tag_after_plain_cash_stops():
    # JPM/PG/BAC-style: CashAndCashEquivalentsAtCarryingValue stops; restricted-cash combined tag continues.
    old = {"units": {"USD": [{"val": 10, "end": "2019-09-30", "form": "10-Q", "filed": "2019-11-01"}]}}
    new = {"units": {"USD": [{"val": 55, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-01"}]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "CashAndCashEquivalentsAtCarryingValue": old,
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": new,
    })).history("AAPL")
    assert h["cash"][-1] == {"value": 55, "period_end": "2026-09-30", "form": "10-Q",
                             "tag": "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
                             "start": None}


def test_history_uses_long_term_debt_and_profit_loss_fallbacks():
    debt = {"units": {"USD": [{"val": 200, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-01"}]}}
    profit = {"units": {"USD": [_quarter(12, "2026-09-30", "2026-07-01")]}}
    h = edgar.Edgar("ua", session=_facts_session({
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities": debt,
        "ProfitLoss": profit,
    })).history("AAPL")
    assert h["long_term_debt"][-1]["value"] == 200
    assert h["net_income"][-1]["value"] == 12


@pytest.mark.parametrize("typed, expected_cik", [("BRK.B", 1067983), ("BF.B", 14693), ("brk-b", 1067983)])
def test_cik_normalizes_dotted_share_class_tickers(typed, expected_cik):
    session = FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={
            "0": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire"},
            "1": {"cik_str": 14693, "ticker": "BF-B", "title": "Brown Forman"},
        }),
    })
    assert edgar.Edgar("ua", session=session).cik(typed) == expected_cik


@pytest.mark.parametrize("ticker, expected_cik", [("AES", 874761), ("TECH", 842023)])
def test_cik_uses_overrides_for_tickers_missing_from_sec_map(ticker, expected_cik):
    session = FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple"},
        }),
    })
    assert edgar.Edgar("ua", session=session).cik(ticker) == expected_cik


def test_history_falls_back_to_predecessor_when_successor_lacks_trailing_year():
    # XOM-style: ticker map points at a sparse successor shell; predecessor has the annual series.
    successor_cik, predecessor_cik = 2115436, 34088
    sparse = {
        "Revenues": {"units": {"USD": [
            _quarter(10, "2026-09-30", "2026-07-01"),
        ]}},
    }
    rich = {
        "Revenues": {"units": {"USD": [
            _quarter(10, "2025-09-30", "2025-07-01", "2025-11-01"),
            _quarter(11, "2025-12-31", "2025-10-01", "2026-02-01"),
            _quarter(12, "2026-03-31", "2026-01-01", "2026-05-01"),
            _quarter(13, "2026-06-30", "2026-04-01", "2026-08-01"),
            _quarter(14, "2026-09-30", "2026-07-01", "2026-11-01"),
        ]}},
    }
    session = FakeSession({
        edgar.TICKERS_URL: FakeResponse(json_data={
            "0": {"cik_str": successor_cik, "ticker": "XOM", "title": "ExxonMobil Holdings"},
        }),
        edgar.FACTS_URL.format(cik=successor_cik): FakeResponse(json_data={"facts": {"us-gaap": sparse}}),
        edgar.FACTS_URL.format(cik=predecessor_cik): FakeResponse(json_data={"facts": {"us-gaap": rich}}),
    })
    h = edgar.Edgar("ua", session=session).history("XOM")
    assert [p["value"] for p in h["revenue"]] == [10, 11, 12, 13, 14]
    assert edgar.trailing_year(h)["revenue"]["value"] == 50


def test_history_never_uses_cash_equivalents_alone_as_cash():
    # CashEquivalentsAtCarryingValue leaves out cash itself, so it would understate the total.
    partial = {"units": {"USD": [{"val": 40, "end": "2026-09-30", "form": "10-Q", "filed": "2026-12-01"}]}}
    total = {"units": {"USD": [{"val": 55, "end": "2026-09-30", "form": "10-Q", "filed": "2026-11-01"}]}}
    assert "cash" not in edgar.Edgar("ua", session=_facts_session(
        {"CashEquivalentsAtCarryingValue": partial})).history("AAPL")
    h = edgar.Edgar("ua", session=_facts_session({
        "CashEquivalentsAtCarryingValue": partial,
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": total})).history("AAPL")
    assert [p["value"] for p in h["cash"]] == [55]
