"""Did the AI's calls (and your filtering of them) beat SPY?"""
from __future__ import annotations

from datetime import date

import pandas as pd

from desk import config, db
from desk import market_calendar as mc

APPROVED = ("approved", "filled", "unfillable")
_COLUMNS = ["proposal_id", "ticker", "action", "status", "confidence", "horizon",
            "ticker_return", "spy_return", "excess"]


def update_outcomes(conn, today: date) -> int:
    added = 0
    for p in conn.execute("SELECT id, ticker, as_of_date FROM proposals").fetchall():
        entry = mc.next_trading_day(date.fromisoformat(p["as_of_date"]))
        e_t = db.get_price(conn, p["ticker"], entry, "open")
        e_s = db.get_price(conn, config.BENCHMARK, entry, "open")
        if e_t is None or e_s is None:
            continue
        for horizon, n in config.HORIZONS.items():
            target = mc.add_trading_days(entry, n)
            if target > today:
                continue
            if conn.execute("SELECT 1 FROM outcomes WHERE proposal_id=? AND horizon=?", (p["id"], horizon)).fetchone():
                continue
            x_t = db.get_price(conn, p["ticker"], target, "close")
            x_s = db.get_price(conn, config.BENCHMARK, target, "close")
            if x_t is None or x_s is None:
                continue
            conn.execute("INSERT INTO outcomes (proposal_id, horizon, ticker_return, spy_return, measured_on) "
                         "VALUES (?, ?, ?, ?, ?)", (p["id"], horizon, x_t / e_t - 1, x_s / e_s - 1, target.isoformat()))
            added += 1
    conn.commit()
    return added


def outcome_frame(conn) -> pd.DataFrame:
    df = pd.read_sql_query(
        "SELECT o.proposal_id, p.ticker, p.action, p.status, p.confidence, o.horizon, o.ticker_return, o.spy_return "
        "FROM outcomes o JOIN proposals p ON p.id = o.proposal_id", conn)
    if df.empty:
        return pd.DataFrame(columns=_COLUMNS)
    sign = df["action"].map({"buy": 1, "sell": -1})
    df["excess"] = sign * (df["ticker_return"] - df["spy_return"])
    return df[_COLUMNS]


_CONFIDENCE_AS_PROBABILITY = {"low": 0.33, "medium": 0.66, "high": 0.9}


def calibration_score(df: pd.DataFrame, horizon: str) -> float | None:
    """Brier score: treats stated confidence as an implied probability of beating SPY, and checks it
    against what actually happened. 0 is perfect; 0.25 is what a coin flip scores; lower is better."""
    d = df[df["horizon"] == horizon]
    if d.empty:
        return None
    prob = d["confidence"].map(_CONFIDENCE_AS_PROBABILITY)
    outcome = (d["excess"] > 0).astype(float)
    return float(((prob - outcome) ** 2).mean())


def summarize(df: pd.DataFrame, horizon: str) -> pd.DataFrame:
    d = df[df["horizon"] == horizon]
    groups = {
        "All AI calls": d,
        "Calls you approved": d[d["status"].isin(APPROVED)],
        "Calls you rejected": d[d["status"] == "rejected"],
        "Calls left to expire": d[d["status"] == "expired"],
        "High confidence": d[d["confidence"] == "high"],
        "Medium confidence": d[d["confidence"] == "medium"],
        "Low confidence": d[d["confidence"] == "low"],
    }
    rows = []
    for name, g in groups.items():
        n = len(g)
        rows.append({"group": name, "calls": n,
                     "avg_vs_spy": float(g["excess"].mean()) if n else None,
                     "beat_spy_rate": float((g["excess"] > 0).mean()) if n else None})
    return pd.DataFrame(rows)
