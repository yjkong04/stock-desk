"""Macro context from FRED (St. Louis Fed)."""
from __future__ import annotations

import requests

from desk.fetch.http import HttpGetter

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"


def fred_latest(series_ids: list[str], api_key: str, session: HttpGetter = requests,
                n: int = 2) -> tuple[list[dict], list[str]]:
    if not api_key:
        return [], list(series_ids)
    rows: list[dict] = []
    failed: list[str] = []
    for sid in series_ids:
        try:
            resp = session.get(FRED_URL, params={"series_id": sid, "api_key": api_key, "file_type": "json",
                                                 "sort_order": "desc", "limit": n}, timeout=30)
            resp.raise_for_status()
            for o in resp.json()["observations"]:
                if o["value"] != ".":
                    rows.append({"series_id": sid, "date": o["date"], "value": float(o["value"])})
        except Exception:
            failed.append(sid)
    return rows, failed
