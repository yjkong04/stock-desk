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


def _fills_through(conn, day: date | None) -> list[dict]:
    """Fills up to `day` (default: all), with `shares` restated as the shares they have become by then.

    The fills table itself keeps what really traded; splits are only taken into account here."""
    through = "9999-12-31" if day is None else day.isoformat()
    splits: dict[str, dict[str, float]] = {}
    out = []
    for f in conn.execute("SELECT ticker, side, shares, price, filled_on FROM fills WHERE filled_on<=? ORDER BY id",
                          (through,)).fetchall():
        t = f["ticker"]
        if t not in splits:
            splits[t] = db.splits_for(conn, t)
        factor = db.split_factor(splits[t], f["filled_on"], through)
        out.append({"ticker": t, "side": f["side"], "shares": f["shares"] * factor,
                    "amount": f["shares"] * f["price"]})  # dollars traded; a split doesn't change them
    return out


def positions(conn, day: date | None = None) -> dict[str, float]:
    """Shares held at the end of `day` (default: now), counted in that day's shares."""
    held: dict[str, float] = {}
    for f in _fills_through(conn, day):
        held[f["ticker"]] = held.get(f["ticker"], 0.0) + (f["shares"] if f["side"] == "buy" else -f["shares"])
    return {t: sh for t, sh in held.items() if sh > 1e-9}


def cost_basis(conn, day: date | None = None) -> dict[str, float]:
    """Dollars paid for the shares still held (average-cost method). A split leaves this total alone;
    only the cost per share changes."""
    held: dict[str, float] = {}
    cost: dict[str, float] = {}
    for f in _fills_through(conn, day):
        t = f["ticker"]
        before = held.get(t, 0.0)
        if f["side"] == "buy":
            held[t] = before + f["shares"]
            cost[t] = cost.get(t, 0.0) + f["amount"]
        elif before > 0:
            held[t] = max(0.0, before - f["shares"])
            cost[t] = cost[t] * held[t] / before
    return {t: cost[t] for t, sh in held.items() if sh > 1e-9}


def cash(conn, day: date | None = None) -> float:
    traded = sum(f["amount"] if f["side"] == "sell" else -f["amount"] for f in _fills_through(conn, day))
    return starting_capital(conn) + traded


def held_prices(conn, day: date) -> dict[str, float]:
    out = {}
    for t in positions(conn, day):
        p = db.latest_close_on_or_before(conn, t, day)
        if p is not None:
            out[t] = p
    return out


def state_at(conn, prices: dict[str, float], day: date) -> PortfolioState:
    """Cash and holdings at `day`. `prices` must be per share as shares exist on `day`."""
    pos = positions(conn, day)
    missing = [t for t in pos if t not in prices]
    if missing:
        raise KeyError(f"No price for held tickers: {', '.join(missing)}")
    return PortfolioState(cash=cash(conn, day), holdings_value={t: sh * prices[t] for t, sh in pos.items()})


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
        state = state_at(conn, _marks_at_open(conn, session_day), session_day)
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
            held_shares = positions(conn, session_day).get(p["ticker"], 0.0)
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
    need = [config.BENCHMARK] + sorted(positions(conn, day))
    return [t for t in need if db.get_price(conn, t, day, "close") is None]


def _equity_row(conn, day: date) -> dict | None:
    """What the portfolio, and the same money in SPY, was worth at the close of `day`."""
    spy = db.latest_close_on_or_before(conn, config.BENCHMARK, day)
    base = db.get_setting(conn, "spy_base_close")
    if spy is None or base is None:
        return None
    base_date = db.get_setting(conn, "spy_base_date", day.isoformat())
    spy_growth = db.split_factor(db.splits_for(conn, config.BENCHMARK), base_date, day.isoformat())
    state = state_at(conn, held_prices(conn, day), day)
    return {"date": day.isoformat(), "portfolio_value": state.portfolio_value, "cash": state.cash,
            "spy_value": starting_capital(conn) * spy * spy_growth / float(base)}


def mark_to_market(conn, day: date) -> dict | None:
    spy = db.latest_close_on_or_before(conn, config.BENCHMARK, day)
    if spy is None:
        return None
    if db.get_setting(conn, "spy_base_close") is None:
        db.set_setting(conn, "spy_base_close", str(spy))
        db.set_setting(conn, "spy_base_date", day.isoformat())
    row = _equity_row(conn, day)
    conn.execute("INSERT OR REPLACE INTO equity (date, portfolio_value, cash, spy_value) "
                 "VALUES (:date, :portfolio_value, :cash, :spy_value)", row)
    conn.commit()
    return row


def _first_day_affected_by_split(conn) -> str | None:
    """The earliest day a stock that later split was already held (or, for SPY, already the yardstick)."""
    since = {r["ticker"]: r["d"] for r in conn.execute("SELECT ticker, MIN(filled_on) AS d FROM fills GROUP BY ticker")}
    base_date = db.get_setting(conn, "spy_base_date")
    if base_date is not None:
        since[config.BENCHMARK] = min(base_date, since.get(config.BENCHMARK, base_date))
    affected = [d for t, d in since.items() if any(ex > d for ex in db.splits_for(conn, t))]
    return min(affected, default=None)


def correct_equity_for_splits(conn) -> int:
    """Recalculate stored daily values that a split may have distorted; returns how many changed.

    Needed when a split is only learned about after a day was marked: the first run after upgrading an
    older database, or a provider reporting it late. Values come from fills, prices and splits alone, so
    running this again changes nothing."""
    first = _first_day_affected_by_split(conn)
    if first is None:
        return 0
    changed = 0
    for old in conn.execute("SELECT * FROM equity WHERE date>=? ORDER BY date", (first,)).fetchall():
        try:
            new = _equity_row(conn, date.fromisoformat(old["date"]))
        except KeyError:  # a held stock has no stored price that far back: keep the value as recorded
            continue
        if new is None or all(math.isclose(new[k], old[k], abs_tol=0.005)
                              for k in ("portfolio_value", "cash", "spy_value")):
            continue
        conn.execute("UPDATE equity SET portfolio_value=:portfolio_value, cash=:cash, spy_value=:spy_value "
                     "WHERE date=:date", new)
        changed += 1
    conn.commit()
    return changed
