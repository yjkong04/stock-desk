"""Did the AI's calls (and your filtering of them) beat SPY?"""
from __future__ import annotations

import math
from datetime import date

import pandas as pd

from desk import config, db
from desk import market_calendar as mc

APPROVED = ("approved", "filled", "unfillable")
_COLUMNS = ["proposal_id", "ticker", "action", "status", "confidence", "horizon",
            "ticker_return", "spy_return", "excess"]


def _return(conn, ticker: str, entry: date, target: date) -> float | None:
    """Return from the open on `entry` to the close on `target`, for someone holding through any splits:
    after a 10-for-1 split, one share bought at entry is ten shares at the target price."""
    bought = db.get_price(conn, ticker, entry, "open")
    sold = db.get_price(conn, ticker, target, "close")
    if bought is None or sold is None:
        return None
    shares = db.split_factor(db.splits_for(conn, ticker), entry.isoformat(), target.isoformat())
    return sold * shares / bought - 1


def running_edge(conn, ticker: str, action: str, as_of: date, today: date) -> float | None:
    """How far ahead of SPY an unsettled call is at the latest close both have, or None before there is one.

    Measured the same way as a settled outcome (entry at the open after `as_of`), and signed the same way:
    positive means the call is right so far, so for a sell the stock is trailing SPY."""
    entry = mc.next_trading_day(as_of)
    row = conn.execute("SELECT MAX(a.date) FROM prices a JOIN prices b ON b.date = a.date AND b.ticker = ? "
                       "WHERE a.ticker = ? AND a.date BETWEEN ? AND ?",
                       (config.BENCHMARK, ticker, entry.isoformat(), today.isoformat())).fetchone()
    if row[0] is None:
        return None
    latest = date.fromisoformat(row[0])
    r_t, r_s = _return(conn, ticker, entry, latest), _return(conn, config.BENCHMARK, entry, latest)
    if r_t is None or r_s is None:
        return None
    return (r_t - r_s) if action == "buy" else (r_s - r_t)


def correct_outcomes_for_splits(conn) -> int:
    """Re-measure stored outcomes of calls whose stock (or SPY) split after the call; returns how many changed.

    An outcome is normally measured once. But one measured before the split was known is simply wrong."""
    changed = 0
    for o in conn.execute("SELECT o.*, p.ticker, p.as_of_date FROM outcomes o "
                          "JOIN proposals p ON p.id = o.proposal_id").fetchall():
        entry = mc.next_trading_day(date.fromisoformat(o["as_of_date"]))
        if not any(ex > entry.isoformat() for t in (o["ticker"], config.BENCHMARK) for ex in db.splits_for(conn, t)):
            continue
        target = date.fromisoformat(o["measured_on"])
        r_t, r_s = _return(conn, o["ticker"], entry, target), _return(conn, config.BENCHMARK, entry, target)
        if r_t is None or r_s is None:
            continue
        if math.isclose(r_t, o["ticker_return"], abs_tol=1e-6) and math.isclose(r_s, o["spy_return"], abs_tol=1e-6):
            continue
        conn.execute("UPDATE outcomes SET ticker_return=?, spy_return=? WHERE proposal_id=? AND horizon=?",
                     (r_t, r_s, o["proposal_id"], o["horizon"]))
        changed += 1
    conn.commit()
    return changed


def update_outcomes(conn, today: date) -> int:
    added = 0
    for p in conn.execute("SELECT id, ticker, as_of_date FROM proposals").fetchall():
        entry = mc.next_trading_day(date.fromisoformat(p["as_of_date"]))
        for horizon, n in config.HORIZONS.items():
            target = mc.add_trading_days(entry, n)
            if target > today:
                continue
            if conn.execute("SELECT 1 FROM outcomes WHERE proposal_id=? AND horizon=?", (p["id"], horizon)).fetchone():
                continue
            r_t, r_s = _return(conn, p["ticker"], entry, target), _return(conn, config.BENCHMARK, entry, target)
            if r_t is None or r_s is None:
                continue
            conn.execute("INSERT INTO outcomes (proposal_id, horizon, ticker_return, spy_return, measured_on) "
                         "VALUES (?, ?, ?, ?, ?)", (p["id"], horizon, r_t, r_s, target.isoformat()))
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
