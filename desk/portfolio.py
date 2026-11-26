"""Paper ledger: proposals → decisions → fills at the next open → cash and positions."""
from __future__ import annotations

import json
import math
from datetime import date, datetime

from desk import clock, config, db
from desk import market_calendar as mc
from desk.rules import PortfolioState, apply_rules


def starting_capital(conn) -> float:
    return float(db.get_setting(conn, "starting_capital", str(config.STARTING_CAPITAL_DEFAULT)))


def set_starting_capital(conn, amount: float) -> None:
    if conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0]:
        raise ValueError("Starting capital can't change after the first trade.")
    if amount <= 0:
        raise ValueError("Starting capital must be more than zero.")
    db.set_setting(conn, "starting_capital", str(float(amount)))
    # No trades yet, so rebuild the curve from the new capital on the next nightly run.
    conn.execute("DELETE FROM equity")
    conn.execute("DELETE FROM settings WHERE key IN ('spy_base_close', 'spy_base_date')")
    conn.commit()


def positions(conn) -> dict[str, float]:
    rows = conn.execute("SELECT ticker, SUM(CASE side WHEN 'buy' THEN shares ELSE -shares END) AS sh "
                        "FROM fills GROUP BY ticker").fetchall()
    return {r["ticker"]: r["sh"] for r in rows if r["sh"] > 1e-9}


def cash(conn) -> float:
    row = conn.execute("SELECT COALESCE(SUM(CASE side WHEN 'sell' THEN shares*price ELSE -shares*price END), 0) "
                       "FROM fills").fetchone()
    return starting_capital(conn) + row[0]


def held_prices(conn, day: date) -> dict[str, float]:
    out = {}
    for t in positions(conn):
        p = db.latest_close_on_or_before(conn, t, day)
        if p is not None:
            out[t] = p
    return out


def state_at(conn, prices: dict[str, float]) -> PortfolioState:
    pos = positions(conn)
    missing = [t for t in pos if t not in prices]
    if missing:
        raise KeyError(f"No price for held tickers: {', '.join(missing)}")
    return PortfolioState(cash=cash(conn), holdings_value={t: sh * prices[t] for t, sh in pos.items()})


def create_proposal(conn, *, run_id: int, ticker: str, as_of_date: date, analysis, size_pct: float,
                    rule_note: str | None, incomplete_data: bool, late: bool, now: datetime) -> int:
    cur = conn.execute(
        "INSERT INTO proposals (run_id, ticker, as_of_date, action, size_pct, thesis, evidence_json, risks_json, "
        "confidence, invalidation, rule_adjustment, incomplete_data, late, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, ticker, as_of_date.isoformat(), analysis.action, size_pct, analysis.thesis,
         json.dumps([e.model_dump() for e in analysis.evidence]), json.dumps(list(analysis.risks)),
         analysis.confidence, analysis.invalidation, rule_note, int(incomplete_data), int(late), clock.iso(now)))
    conn.commit()
    return cur.lastrowid


def decide(conn, proposal_id: int, *, approve: bool, note: str | None, now: datetime) -> None:
    cur = conn.execute(
        "UPDATE proposals SET status=?, decided_at=?, decision_note=? WHERE id=? AND status='pending'",
        ("approved" if approve else "rejected", clock.iso(now), (note or "").strip() or None, proposal_id))
    conn.commit()
    if cur.rowcount != 1:
        raise ValueError(f"Proposal {proposal_id} is not waiting for a decision.")


def _join(*parts: str | None) -> str:
    return " ".join(p for p in parts if p)


def _marks_at_open(conn, day: date) -> dict[str, float]:
    marks = held_prices(conn, day)
    for t in list(marks):
        o = db.get_price(conn, t, day, "open")
        if o is not None:
            marks[t] = o
    return marks


def fill_approved(conn, session_day: date) -> list[int]:
    """Fill every trade approved before this session's open, at this session's open."""
    open_at = mc.session_open(session_day)
    fill_ids: list[int] = []
    for p in conn.execute("SELECT * FROM proposals WHERE status='approved' ORDER BY id").fetchall():
        if clock.parse(p["decided_at"]) >= open_at:
            continue
        price = db.get_price(conn, p["ticker"], session_day, "open")
        if price is None:
            continue
        state = state_at(conn, _marks_at_open(conn, session_day))
        rr = apply_rules(p["action"], p["ticker"], p["size_pct"], state)
        if rr.size_pct <= 0:
            conn.execute("UPDATE proposals SET status='unfillable', rule_adjustment=? WHERE id=?",
                         (_join(p["rule_adjustment"], rr.note or "Nothing left to trade at the open."), p["id"]))
            conn.commit()
            continue
        amount = rr.size_pct * state.portfolio_value
        if p["action"] == "buy":
            fill_price = price * (1 + config.SLIPPAGE)
            shares = math.floor(min(amount, state.cash) / fill_price * 1e6) / 1e6
        else:
            fill_price = price * (1 - config.SLIPPAGE)
            held_shares = positions(conn).get(p["ticker"], 0.0)
            shares = min(amount / price, held_shares)
            if held_shares - shares < 1e-5:
                shares = held_shares  # selling (almost) everything: don't leave float dust behind
        cur = conn.execute("INSERT INTO fills (proposal_id, ticker, side, shares, price, filled_on) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (p["id"], p["ticker"], p["action"], shares, fill_price, session_day.isoformat()))
        conn.execute("UPDATE proposals SET status='filled' WHERE id=?", (p["id"],))
        conn.commit()
        fill_ids.append(cur.lastrowid)
    return fill_ids


def expire_pending(conn, today: date) -> int:
    rows = conn.execute("SELECT id, as_of_date FROM proposals WHERE status='pending'").fetchall()
    ids = [r["id"] for r in rows
           if mc.trading_days_between(date.fromisoformat(r["as_of_date"]), today) >= config.PROPOSAL_EXPIRY_TRADING_DAYS]
    conn.executemany("UPDATE proposals SET status='expired' WHERE id=?", [(i,) for i in ids])
    conn.commit()
    return len(ids)


def unpriced_for_marking(conn, day: date) -> list[str]:
    """SPY and held tickers with no close for exactly `day`. Marking with older closes would be misleading."""
    need = [config.BENCHMARK] + sorted(positions(conn))
    return [t for t in need if db.get_price(conn, t, day, "close") is None]


def mark_to_market(conn, day: date) -> dict | None:
    spy = db.latest_close_on_or_before(conn, config.BENCHMARK, day)
    if spy is None:
        return None
    base = db.get_setting(conn, "spy_base_close")
    if base is None:
        db.set_setting(conn, "spy_base_close", str(spy))
        db.set_setting(conn, "spy_base_date", day.isoformat())
        base = str(spy)
    state = state_at(conn, held_prices(conn, day))
    row = {"date": day.isoformat(), "portfolio_value": state.portfolio_value, "cash": state.cash,
           "spy_value": starting_capital(conn) * spy / float(base)}
    conn.execute("INSERT OR REPLACE INTO equity (date, portfolio_value, cash, spy_value) "
                 "VALUES (:date, :portfolio_value, :cash, :spy_value)", row)
    conn.commit()
    return row
