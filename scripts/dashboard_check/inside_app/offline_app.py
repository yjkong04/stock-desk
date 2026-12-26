"""Run the copy's own app.py with Yahoo and the SEC replaced by made-up answers.

Only the two outside connections are swapped. Everything the app does with an answer (parsing, maths,
drawing) is the app's own code. Any other request fails, as if there were no internet.
"""
import json
import os
import runpy
import sys
from pathlib import Path

import pandas as pd
import requests
import yfinance

ROOT = Path(os.environ["DASHBOARD_CHECK_APP"])
WORLD = json.loads(Path(os.environ["DASHBOARD_CHECK_WORLD"]).read_text())
CIKS = {t: n for n, t in enumerate(WORLD["companies"], 1)}
FLOWS = {"Revenues", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities",
         "PaymentsToAcquirePropertyPlantAndEquipment"}


def fake_download(tickers, start=None, end=None, **_):
    """Yahoo restates prices from before a split, so do the same here."""
    split = WORLD["split"]
    frames = {}
    for t in [tickers] if isinstance(tickers, str) else tickers:
        rows = [r for r in WORLD["prices"].get(t, []) if (start or "") <= r["date"] < (end or "9999")]
        if not rows:
            continue
        ratios = [split["ratio"] if t == split["ticker"] and r["date"] < split["day"] else 1.0 for r in rows]
        frames[t] = pd.DataFrame({
            "Open": [r["open"] / k for r, k in zip(rows, ratios)],
            "Close": [r["close"] / k for r, k in zip(rows, ratios)],
            "Adj Close": [r["adj_close"] for r in rows],
            "Stock Splits": [split["ratio"] if t == split["ticker"] and r["date"] == split["day"] else 0.0
                             for r in rows],
        }, index=pd.to_datetime([r["date"] for r in rows]))
    return pd.concat(frames, axis=1) if frames else pd.DataFrame()


class FakeTicker:
    def __init__(self, ticker: str):
        company = WORLD["companies"].get(ticker, {})
        self.info = {"longName": company.get("name"), "sector": company.get("sector"),
                     "industry": "Made-up industry", "exchange": "NYQ", "marketCap": company.get("market_cap"),
                     "longBusinessSummary": "A made-up company."} if company else {}


def company_facts() -> dict:
    ends = WORLD["quarter_ends"]
    facts = {}
    for tag, millions in WORLD["quarters"].items():
        facts[tag] = {"units": {"USD": [
            {"end": end, "val": m * 1_000_000, "form": "10-Q", "filed": end,
             **({"start": (pd.Timestamp(end) - pd.Timedelta(90, "D")).date().isoformat()} if tag in FLOWS else {})}
            for end, m in zip(ends, millions)]}}
    return {"facts": {"us-gaap": facts}}


def fake_request(self, method, url, **_):
    if url.endswith("company_tickers.json"):
        body = {str(n): {"ticker": t, "title": WORLD["companies"][t]["name"], "cik_str": n} for t, n in CIKS.items()}
    elif url.endswith(f"CIK{CIKS['ALFA']:010d}.json") and "companyfacts" in url:
        body = company_facts()
    else:
        raise requests.ConnectionError("The dashboard check has no internet")
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps(body).encode()
    return response


# setattr, because the stand-ins accept only what the app uses and so don't match the full signatures.
setattr(requests.Session, "request", fake_request)
setattr(yfinance, "download", fake_download)
setattr(yfinance, "Ticker", FakeTicker)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
