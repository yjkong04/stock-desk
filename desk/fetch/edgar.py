"""SEC EDGAR: filings, Form 4 insider filings, and XBRL fundamentals. Free and official."""
from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta

import requests

from desk.fetch import form4
from desk.fetch.http import HttpGetter

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
# The SEC allows 10 requests a second per person. The nightly job and the dashboard are separate processes
# that can run at once, so each keeps to half of that.
MIN_REQUEST_INTERVAL_S = 0.2
# Each Form 4 costs one extra request. Past this many per ticker, the rest keep just their date and link.
MAX_FORM4_FETCHES = 40
FILING_FORMS = {"10-K", "10-Q", "8-K", "S-1", "DEF 14A"}
FACT_TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    "net_income": ["NetIncomeLoss"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    # Added per docs/decisions/0007-expanded-fundamentals-coverage.md -- unlock Price/Book and
    # Price/Free-cash-flow. Same us-gaap/USD shape as every tag above, no new namespace needed.
    "stockholders_equity": ["StockholdersEquity"],
    "capital_expenditures": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsForCapitalImprovements"],
}
# Used only for a period none of the tags above cover, so they fill gaps and never change a figure. Many
# companies moved to one of these around 2018: utilities to the second, banks to the third. Equity,
# capex, cash, debt and net income have the same abandoned-tag pattern (UNH equity, AMZN/NVDA/HD
# capex, JPM/PG/BAC cash).
BACKUP_FACT_TAGS = {
    "revenue": ["RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue",
                "RevenuesNetOfInterestExpense"],
    "stockholders_equity": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "capital_expenditures": ["PaymentsToAcquireProductiveAssets"],
    "cash": ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "CashEquivalentsAtCarryingValue"],
    "long_term_debt": ["LongTermDebtAndCapitalLeaseObligations",
                       "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"],
    "net_income": ["ProfitLoss"],
}
# company_tickers.json sometimes omits live NYSE/Nasdaq filers (AES, TECH as of 2026-12). Looked up
# from each filer's submissions JSON and kept here so universe refresh and the nightly bundle still
# resolve them. Prefer fixing via the public ticker map when the SEC restores the rows.
TICKER_CIK_OVERRIDES = {
    "AES": 874761,
    "TECH": 842023,
}
# Successor shells can appear in the ticker map before they carry a usable annual XBRL history.
# Map successor CIK -> predecessor CIK; history() falls back when the successor cannot support a
# trailing twelve-month total for any flow metric.
PREDECESSOR_CIKS = {
    2115436: 34088,  # XOM: ExxonMobil Holdings Corp -> Exxon Mobil Corp
}


class EdgarError(RuntimeError):
    pass


class EdgarBlocked(EdgarError):
    """The SEC refused a request (403 or 429), usually for going too fast. Asking again makes it worse."""


class Edgar:
    def __init__(self, user_agent: str, session: HttpGetter = requests):
        if not user_agent:
            raise EdgarError("SEC_USER_AGENT is not set in .env")
        self.headers = {"User-Agent": user_agent}
        self.session = session
        self._companies: list[dict] | None = None
        self._throttle = threading.Lock()  # Streamlit shares one client across threads
        self._last_request: float | None = None

    def _get(self, url: str):
        with self._throttle:
            if self._last_request is not None:
                wait = self._last_request + MIN_REQUEST_INTERVAL_S - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
            self._last_request = time.monotonic()
        resp = self.session.get(url, headers=self.headers, timeout=30)
        if resp.status_code in (403, 429):
            raise EdgarBlocked(f"SEC refused the request ({resp.status_code})")
        resp.raise_for_status()
        return resp

    def _get_json(self, url: str):
        return self._get(url).json()

    def _load_companies(self) -> list[dict]:
        if self._companies is None:
            data = self._get_json(TICKERS_URL)
            self._companies = [{"ticker": v["ticker"].upper(), "name": v["title"], "cik": int(v["cik_str"])}
                               for v in data.values()]
        return self._companies

    def cik(self, ticker: str) -> int:
        """Resolve a ticker to its SEC CIK. Share-class dots become dashes (BRK.B -> BRK-B), matching
        the SEC ticker file and Yahoo. Overrides cover filers missing from company_tickers.json."""
        t = sec_ticker(ticker)
        if t in TICKER_CIK_OVERRIDES:
            return TICKER_CIK_OVERRIDES[t]
        for row in self._load_companies():
            if row["ticker"] == t:
                return row["cik"]
        raise EdgarError(f"{ticker} not found in the SEC ticker list (ETFs and foreign companies often aren't).")

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """Match a free-text query against tickers and company names from the SEC's company_tickers.json,
        which covers every SEC-registered US filer. Exact ticker matches rank first, then ticker prefixes,
        then substring matches on ticker or company name."""
        q = query.strip().upper()
        if not q:
            return []
        exact, starts, contains = [], [], []
        for row in self._load_companies():
            ticker, name = row["ticker"], row["name"].upper()
            if ticker == q:
                exact.append(row)
            elif ticker.startswith(q):
                starts.append(row)
            elif q in ticker or q in name:
                contains.append(row)
        return [{"ticker": r["ticker"], "name": r["name"]} for r in (exact + starts + contains)[:limit]]

    def filings(self, ticker: str, since: date) -> tuple[list[dict], list[dict]]:
        """(regular filings, insider Form 4 filings), newest first. Each insider item also has
        `amounts_parsed`; when True it carries form4.parse()'s `insiders` and `transactions`."""
        cik = self.cik(ticker)
        recent = self._get_json(SUBMISSIONS_URL.format(cik=cik))["filings"]["recent"]
        regular, insider = [], []
        for form, filed, acc, doc, desc in zip(recent["form"], recent["filingDate"], recent["accessionNumber"],
                                               recent["primaryDocument"], recent["primaryDocDescription"]):
            if date.fromisoformat(filed) < since:
                continue
            item = {"form": form, "filed": filed, "description": desc,
                    "url": ARCHIVE_URL.format(cik=cik, acc=acc.replace("-", ""), doc=doc)}
            if form == "4":
                insider.append(item)
            elif form in FILING_FORMS:
                regular.append(item)
        self._add_form4_details(insider, cik)
        return regular, insider

    def _add_form4_details(self, items: list[dict], cik: int) -> None:
        """Best effort: a filing that can't be fetched or parsed keeps its date and link."""
        for item in items:
            item["amounts_parsed"] = False
        for item in items[:MAX_FORM4_FETCHES]:
            try:
                item.update(form4.parse(self._get(_raw_xml_url(item["url"])).content, cik), amounts_parsed=True)
            except (EdgarBlocked, requests.ConnectionError, requests.Timeout):
                return  # the next filing would fail the same way, or make a block last longer
            except (form4.Form4Error, requests.RequestException):
                continue

    def fundamentals(self, ticker: str) -> dict[str, dict]:
        """The single latest reported value per metric. A thin view over history() -- kept as its
        own method since most callers (the nightly analyst bundle, the watchlist/research pages)
        only need the latest snapshot, not the full series."""
        return {name: periods[-1] for name, periods in self.history(ticker).items()}

    def history(self, ticker: str) -> dict[str, list[dict]]:
        """Every reported periodic value per metric, oldest to newest -- not just the latest.
        One entry per distinct period_end; when multiple tags or filings report the same
        period_end (a company switching XBRL tags over time, or a 10-Q reporting both a quarter
        and a cumulative year-to-date value with the same end date), the same disambiguation as
        the old single-value fundamentals() used applies per end date: prefer the shorter span
        (quarter over year-to-date) and, if that ties, the most recently filed value.

        When the ticker-map CIK is a successor registrant without enough history for a trailing
        twelve-month total, falls back to a known predecessor CIK (see PREDECESSOR_CIKS)."""
        cik = self.cik(ticker)
        result = self._history_for_cik(cik)
        pred = PREDECESSOR_CIKS.get(cik)
        if pred is not None and not _supports_trailing_year(result):
            return self._history_for_cik(pred)
        return result

    def _history_for_cik(self, cik: int) -> dict[str, list[dict]]:
        facts = self._get_json(FACTS_URL.format(cik=cik)).get("facts", {}).get("us-gaap", {})
        result: dict[str, list[dict]] = {}
        for name, tags in FACT_TAGS.items():
            by_end = {**_best_by_end(facts, BACKUP_FACT_TAGS.get(name, [])), **_best_by_end(facts, tags)}
            if by_end:
                result[name] = [
                    {"value": u["val"], "period_end": end, "form": u["form"], "tag": tag, "start": u.get("start")}
                    for end, (tag, u) in sorted(by_end.items())
                ]
        return result


def sec_ticker(ticker: str) -> str:
    """Normalize a ticker the way the SEC ticker file and Yahoo spell share classes: BRK.B -> BRK-B.
    Other endings (``.L``, ``.TO``) are left alone — those are exchanges, not share classes.
    Same rule as `desk.db.dashed_share_class` (kept local so fetch never imports db)."""
    return re.sub(r"\.([ABC])$", r"-\1", ticker.strip().upper())


def _raw_xml_url(url: str) -> str:
    """The SEC links a Form 4 as .../xslF345X05/form4.xml, a web page rendered from the XML. The XML
    itself is the same path without the xsl folder. We keep citing the readable page."""
    return re.sub(r"/xsl[^/]*/(?=[^/]+$)", "/", url)


def _supports_trailing_year(history: dict[str, list[dict]]) -> bool:
    """True when at least one flow metric can form a trailing twelve-month total. Used to decide
    whether a sparse successor registrant should fall back to its predecessor's XBRL history."""
    return bool(trailing_year(history))


def _span_days(period: dict) -> int | None:
    start = period.get("start")
    if not start:
        return None
    try:
        return (date.fromisoformat(period["period_end"]) - date.fromisoformat(start)).days
    except (KeyError, ValueError, TypeError):
        return None


def is_quarterly_period(period: dict) -> bool:
    """True for a single-quarter (~91-day) duration fact. Lets a consumer (e.g. the Research
    page's trailing-twelve-month toggle) tell a quarterly-cadence history() series apart from an
    annual-cadence one or an instant (balance-sheet) one, using the same threshold quarterly_only
    uses, rather than each caller picking its own magic number."""
    span = _span_days(period)
    return span is not None and span <= 100


def quarterly_only(history: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Restrict a history() result to a single, consistent reporting cadence per metric.

    SEC filers generally don't file a standalone Q4 10-Q -- Q4 only ever shows up folded into
    the 10-K's full fiscal-year total. That means history() legitimately contains both ~91-day
    quarterly facts (from 10-Qs) and ~365-day full-year facts (from 10-Ks) in the same series,
    at different period_end dates, with nothing to dedupe them against each other. A trend chart
    or YoY growth calculation that naively uses the combined series mixes bases -- a ~4x-larger
    annual total next to three quarters a quarter of its size -- producing a misleading sawtooth
    that looks like real volatility but isn't.

    Prefers the quarterly series when there are at least 2 such points (enough for a trend);
    otherwise falls back to the annual-only series. Balance-sheet ("instant", no start date)
    metrics like cash/debt/assets/liabilities have no such ambiguity and pass through unfiltered.
    """
    result: dict[str, list[dict]] = {}
    for name, periods in history.items():
        if any(p.get("start") is None for p in periods):
            result[name] = periods
            continue
        quarterly = [p for p in periods if is_quarterly_period(p)]
        annual = [p for p in periods if (span := _span_days(p)) is not None and span > 300]
        if len(quarterly) >= 2:
            result[name] = quarterly
        elif annual:
            result[name] = annual
    return result


_YEAR_TOLERANCE_DAYS = 10  # fiscal years of 52 or 53 weeks end on slightly different dates


def _total_between(periods: list[dict], after: date, through: date) -> float | None:
    """The sum of reported periods that together cover the days after `after` up to `through`, or None if
    there's a gap. Works backwards from the end, one period at a time."""
    tolerance = timedelta(days=_YEAR_TOLERANCE_DAYS)
    total, cursor = 0.0, through
    while cursor - after > tolerance:
        # Starting by the cursor means each step moves back, so a period of a few days can't be picked twice.
        ending_here = [p for p in periods if abs(date.fromisoformat(p["period_end"]) - cursor) <= tolerance
                       and after - tolerance <= date.fromisoformat(p["start"]) <= cursor]
        if not ending_here:
            return None
        period = min(ending_here, key=lambda p: abs(date.fromisoformat(p["period_end"]) - cursor))
        total += period["value"]
        cursor = date.fromisoformat(period["start"]) - timedelta(days=1)
    return total


def trailing_year(history: dict[str, list[dict]]) -> dict[str, dict]:
    """Each flow metric (revenue, profit, cash flow) summed over the 12 months to its latest period end.

    Takes the unfiltered history(). Two things rule out adding up the last four entries: companies don't file
    a separate fourth quarter, and 10-Qs give cash flow only for the year to date. So when four quarters in a
    row aren't available, this is the usual calculation: last full year + this year so far - the same part of
    last year. A metric without the filings for that is left out, never estimated. Balance-sheet metrics
    (cash, debt) are amounts on a day, not over a year, so they are left out too."""
    year = timedelta(days=365)
    result: dict[str, dict] = {}
    for name, all_periods in history.items():
        periods = [p for p in all_periods if _span_days(p) is not None]
        if not periods:
            continue
        latest = periods[-1]
        end = date.fromisoformat(latest["period_end"])
        total = _total_between(periods, end - year, end)
        if total is None:
            full_years = [p for p in periods if abs((_span_days(p) or 0) - 364) <= _YEAR_TOLERANCE_DAYS]
            if not full_years:
                continue
            full_year = full_years[-1]
            year_end = date.fromisoformat(full_year["period_end"])
            before_year = date.fromisoformat(full_year["start"]) - timedelta(days=1)
            so_far = _total_between(periods, year_end, end)
            same_part_last_year = _total_between(periods, before_year, end - year)
            if end - year_end > year or so_far is None or same_part_last_year is None:
                continue
            total = full_year["value"] + so_far - same_part_last_year
        result[name] = {**latest, "value": total, "start": (end - year + timedelta(days=1)).isoformat()}
    return result


def _best_by_end(facts: dict, tags: list[str]) -> dict[str, tuple[str, dict]]:
    """The best (tag, fact) for each period end, across `tags`."""
    by_end: dict[str, tuple[str, dict]] = {}
    for tag in tags:
        for u in facts.get(tag, {}).get("units", {}).get("USD") or []:
            if u.get("form") not in ("10-Q", "10-K") or "end" not in u:
                continue
            end = u["end"]
            if end not in by_end or _fact_key(u) > _fact_key(by_end[end][1]):
                by_end[end] = (tag, u)
    return by_end


def _fact_key(u: dict) -> tuple[str, str, str]:
    # Same period end: a 10-Q reports both a quarter and a year-to-date value. The later start is the shorter span.
    # Instant facts (cash, assets) have no start, so they sort as "".
    return (u["end"], u.get("start") or "", u.get("filed", ""))
