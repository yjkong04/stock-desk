"""Fill a throwaway database with the made-up world. Runs inside the copy, using the copy's own code.

Raw facts (prices, proposals, a split) are written directly. The ledger is then produced the way the
nightly job does it: fill approved trades, value the portfolio, score old calls. So a bug in that code
reaches the screen, where it can be compared with world.py's independent figures.

Usage: python seed.py <world.json>   (DESK_DATA_DIR and DESK_FIDELITY_DIR must point at the throwaway folders)
"""
import csv
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from desk import config, db, portfolio, scorecard, snapshot
from desk import market_calendar as mc

world = json.loads(Path(sys.argv[1]).read_text())
days = [date.fromisoformat(d) for d in world["days"]]


def night_after(day: date) -> datetime:
    """12:00am Eastern on the following calendar day, when the nightly job starts."""
    return datetime.combine(day + timedelta(days=1), time(0, 0), ZoneInfo("America/New_York"))


def has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def add_proposal(conn, run_id: int, p: dict) -> int:
    day = days[p["as_of"]]
    evidence = [{"claim": "Quarterly report shows slower orders", "url": "https://example.com/report"}]
    return conn.execute(
        "INSERT INTO proposals (run_id, ticker, as_of_date, action, size_pct, thesis, evidence_json, risks_json, "
        "confidence, invalidation, rule_adjustment, incomplete_data, late, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, p["ticker"], day.isoformat(), p["action"], p["size_pct"], p["thesis"], json.dumps(evidence),
         json.dumps(["A made-up risk"]), p["confidence"], "Orders pick up again", p["rule_note"],
         int(p["incomplete"]), int(p["late"]), night_after(day).astimezone(timezone.utc).isoformat())).lastrowid


def seed_ledger(conn) -> None:
    db.set_setting(conn, "starting_capital", str(world["start_capital"]))
    split = world["split"]
    for ticker, rows in world["prices"].items():
        db.upsert_prices(conn, [{**r, "ticker": ticker, "source": "made up"} for r in rows])
    db.save_split(conn, split["ticker"], split["day"], split["ratio"], "made up")
    old_run = db.create_run(conn, days[0], "nightly", night_after(days[0]))
    db.finish_run(conn, old_run, "ok", None, night_after(days[0]) + timedelta(minutes=9))

    for p in world["proposals"]:
        pid = add_proposal(conn, old_run, p)
        decided = night_after(days[p["as_of"]]) + timedelta(hours=8)  # before the next open
        if p["outcome"] in ("approved", "rejected"):
            portfolio.decide(conn, pid, approve=p["outcome"] == "approved", note=p["note"], now=decided)
        elif p["outcome"] == "expired":
            conn.execute("UPDATE proposals SET status='expired' WHERE id=?", (pid,))
    conn.commit()
    for day in days[world["mark_from"]:]:
        portfolio.fill_approved(conn, day)
        portfolio.mark_to_market(conn, day)
    scorecard.update_outcomes(conn, days[-1])


def seed_runs_and_text(conn) -> None:
    before, last = days[-2], days[-1]
    partial = db.create_run(conn, before, "nightly", night_after(before))
    db.record_ticker(conn, partial, "ALFA", "ok")
    db.record_ticker(conn, partial, "BRVO", "failed", "Connection dropped (made up)")
    db.finish_run(conn, partial, "partial", "1 ticker failed", night_after(before) + timedelta(minutes=10))
    final = db.create_run(conn, last, "nightly", night_after(last))
    for ticker in ("ALFA", "BRVO", "CHRL", "NEWX"):
        db.record_ticker(conn, final, ticker, "ok")
    db.save_summary(conn, final, "ALFA", last, json.dumps({"summary": "ALFA is growing steadily."}))
    db.save_digest(conn, final, last, world["digest"])
    db.finish_run(conn, final, "ok", None, night_after(last) + timedelta(minutes=12))
    db.upsert_macro(conn, [{"series_id": "DGS10", "date": before.isoformat(), "value": 4.31},
                           {"series_id": "DGS10", "date": last.isoformat(), "value": 4.25}])
    for offset, ticker in enumerate(("ALFA", "BRVO", "CHRL", "NEWX")):
        db.add_ticker(conn, ticker, night_after(days[0]) + timedelta(minutes=offset))
    snapshot.save(config.RAW_DIR, last, "ticker_ALFA", {"data": {"fundamentals": {}, "insider_filings": [{
        "url": "https://example.com/form4", "filed": before.isoformat(), "amounts_parsed": True,
        "insiders": [{"name": "Pat Example", "role": "Director"}],
        "transactions": [{"date": before.isoformat(), "category": "open_market_buy", "shares": 1500, "price": 118.0,
                          "value": 177000.0, "security": "Common Stock", "ownership": "direct",
                          "shares_held_after": 4200}]}]}})


def seed_screening(conn) -> None:
    now = night_after(days[-1])
    db.upsert_universe_candidates(conn, [{"ticker": t, "name": world["companies"][t]["name"]}
                                         for t in world["screen"]], now)
    db.upsert_universe_metrics(conn, [
        {"ticker": t, "metric_key": k, "value": v, "category": "made up", "as_of": days[-1].isoformat(),
         "source": "made up", "retrieved_at": now.isoformat()}
        for t, metrics in world["screen"].items() for k, v in metrics.items()])


def seed_holdings() -> None:
    config.FIDELITY_DIR.mkdir(parents=True, exist_ok=True)
    with (config.FIDELITY_DIR / "made_up_positions.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["Account Number", "Symbol", "Description", "Current Value"])
        out.writerows([world["account_number"], s, d, f"${v:,.2f}"] for s, d, v in world["holdings"])
    with config.EXPENSE_RATIOS_PATH.open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["ticker", "expense_ratio_pct"])
        out.writerows(world["expense_ratios"].items())


assert mc.last_completed_session(datetime.now(timezone.utc)) >= days[-1]
connection = db.connect(config.DB_PATH)
if connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]:
    sys.exit(f"{config.DB_PATH} already has data in it. Refusing to add made-up data to it.")
seed_ledger(connection)
seed_runs_and_text(connection)
if has_table(connection, "universe_metrics"):
    seed_screening(connection)
seed_holdings()
connection.close()
