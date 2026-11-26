"""Morning Brief: run status, market context, what's waiting, the overnight digest."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from desk import clock, config, db
from desk import market_calendar as mc
from desk.ui.components import card, esc, esc_block, fmt_date, fmt_pct, fmt_time, show, stat, status_dot, tone

TZ = ZoneInfo(config.MARKET_TZ)


def status_line(run, failed_n: int, expected_day: date, now: datetime) -> tuple[str, str]:
    local = now.astimezone(TZ)
    if run is None:
        return "muted", "No runs yet. The first one happens tonight at 12am."
    as_of = date.fromisoformat(run["as_of_date"])
    deadline = datetime.combine(expected_day + timedelta(days=1), time(10, 30), TZ)
    if as_of < expected_day and now >= deadline:
        return "loss", (f"Missed: there's no run for {fmt_date(expected_day, local.date())}. "
                        "Check that your Mac was awake, or run it by hand.")
    retry_hint = " A retry runs at 10am." if local.hour < 10 else ""
    status = run["status"]
    if status == "running":
        return "muted", "A run is in progress."
    if status == "ok":
        finished = clock.parse(run["finished_at"])
        return "gain", f"The last run finished at {fmt_time(finished)} on {fmt_date(finished.astimezone(TZ).date(), local.date())}."
    if status == "partial":
        word = "ticker" if failed_n == 1 else "tickers"
        return "warn", f"The last run was partial: {failed_n} {word} failed.{retry_hint}"
    if status == "failed":
        return "loss", f"The last run failed.{retry_hint}"
    return "muted", "The last run was skipped."


def render(conn, now: datetime) -> None:
    local_today = now.astimezone(TZ).date()
    show(f'<p class="sd-label">{esc(fmt_date(local_today, local_today))}</p>')
    run = db.latest_run(conn)
    failed_n = db.failed_count(conn, run["id"]) if run else 0
    level, text = status_line(run, failed_n, mc.last_completed_session(now), now)
    show(status_dot(level, text))

    c1, c2, c3 = st.columns(3)
    spy = db.recent_closes(conn, config.BENCHMARK, local_today, 2)
    with c1, card("brief-spy"):
        if len(spy) == 2:
            chg = spy[1]["close"] / spy[0]["close"] - 1
            show(stat("SPY, last session", fmt_pct(chg), f"Closed at ${spy[1]['close']:,.2f}", tone(chg)))
        else:
            show(stat("SPY, last session", "—", "No prices yet"))
    with c2, card("brief-rates"):
        ten = db.latest_macro(conn).get("DGS10")
        if ten:
            sub = None if ten["previous"] is None else f"Was {ten['previous']:.2f}% the day before"
            show(stat("10-year Treasury yield", f"{ten['value']:.2f}%", sub))
        else:
            show(stat("10-year Treasury yield", "—", "Add a FRED key to see this"))
    with c3, card("brief-pending"):
        n = db.count_pending(conn)
        show(stat("Waiting for you", str(n), "proposal" if n == 1 else "proposals"))

    with card("brief-digest"):
        show('<p class="sd-card-title">Overnight</p>')
        digest = db.latest_digest(conn)
        if digest:
            paragraphs = "".join(f'<p class="sd-body">{esc_block(p)}</p>' for p in digest["text"].splitlines() if p.strip())
            show(paragraphs)
        else:
            show('<p class="sd-muted">The digest appears after the first nightly run.</p>')
