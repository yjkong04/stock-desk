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
        self._ciks: dict[str, int] | None = None

    def _get_json(self, url: str):
        resp = self.session.get(url, headers=self.headers, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def cik(self, ticker: str) -> int:
        if self._ciks is None:
            data = self._get_json(TICKERS_URL)
            self._ciks = {v["ticker"].upper(): int(v["cik_str"]) for v in data.values()}
        try:
            return self._ciks[ticker.upper()]
        except KeyError:
            raise EdgarError(f"{ticker} not found in the SEC ticker list (ETFs and foreign companies often aren't).")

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
            for tag in tags:
                units = facts.get(tag, {}).get("units", {}).get("USD") or []
                periodic = [u for u in units if u.get("form") in ("10-Q", "10-K") and "end" in u]
                if not periodic:
                    continue
                latest = max(periodic, key=lambda u: (u["end"], u.get("filed", "")))
                result[name] = {"value": latest["val"], "period_end": latest["end"], "form": latest["form"], "tag": tag}
                break
        return result
