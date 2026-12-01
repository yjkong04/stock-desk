"""SEC EDGAR: filings, Form 4 insider filings, and XBRL fundamentals. Free and official."""
from __future__ import annotations

from datetime import date

import requests

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
FILING_FORMS = {"10-K", "10-Q", "8-K", "S-1", "DEF 14A"}
FACT_TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    "net_income": ["NetIncomeLoss"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
}


class EdgarError(RuntimeError):
    pass


class Edgar:
    def __init__(self, user_agent: str, session=requests):
        if not user_agent:
            raise EdgarError("SEC_USER_AGENT is not set in .env")
        self.headers = {"User-Agent": user_agent}
        self.session = session
        self._companies: list[dict] | None = None

    def _get_json(self, url: str):
        resp = self.session.get(url, headers=self.headers, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _load_companies(self) -> list[dict]:
        if self._companies is None:
            data = self._get_json(TICKERS_URL)
            self._companies = [{"ticker": v["ticker"].upper(), "name": v["title"], "cik": int(v["cik_str"])}
                               for v in data.values()]
        return self._companies

    def cik(self, ticker: str) -> int:
        t = ticker.upper()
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
        return regular, insider

    def fundamentals(self, ticker: str) -> dict[str, dict]:
        facts = self._get_json(FACTS_URL.format(cik=self.cik(ticker))).get("facts", {}).get("us-gaap", {})
        result: dict[str, dict] = {}
        for name, tags in FACT_TAGS.items():
            # Consider every tag in the list and keep the one with the newest fact; ties keep list order.
            best = None
            for tag in tags:
                units = facts.get(tag, {}).get("units", {}).get("USD") or []
                periodic = [u for u in units if u.get("form") in ("10-Q", "10-K") and "end" in u]
                if not periodic:
                    continue
                latest = max(periodic, key=_fact_key)
                if best is None or _fact_key(latest) > _fact_key(best[1]):
                    best = (tag, latest)
            if best is not None:
                tag, latest = best
                result[name] = {"value": latest["val"], "period_end": latest["end"], "form": latest["form"],
                                "tag": tag, "start": latest.get("start")}
        return result


def _fact_key(u: dict) -> tuple[str, str, str]:
    # Same period end: a 10-Q reports both a quarter and a year-to-date value. The later start is the shorter span.
    # Instant facts (cash, assets) have no start, so they sort as "".
    return (u["end"], u.get("start") or "", u.get("filed", ""))
