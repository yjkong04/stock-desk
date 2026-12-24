"""Parts of the Play page about last night: run status, market context, the overnight digest."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from desk import clock, config, db
from desk import market_calendar as mc
from desk.ui.components import card, esc_block, fmt_date, fmt_money, fmt_pct, fmt_time, show, status_dot, tone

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


def render_status(conn, now: datetime) -> None:
    run = db.latest_run(conn)
    failed_n = db.failed_count(conn, run["id"]) if run else 0
    show(status_dot(*status_line(run, failed_n, mc.last_completed_session(now), now)))


def snapshot_html(conn, today: date) -> str:
    """SPY's last session and the 10-year yield. Missing data is left out, not zeroed."""
    cells = []
    spy = db.recent_closes(conn, config.BENCHMARK, today, 2)
    if len(spy) == 2:
        change = spy[1]["close"] / spy[0]["close"] - 1
        cells.append(f'<span>SPY, last session<b>{fmt_money(spy[1]["close"])}</b>'
                     f'<small class="sd-{tone(change)}">{fmt_pct(change)}</small></span>')
    ten = db.latest_macro(conn).get("DGS10")
    if ten:
        was = "" if ten["previous"] is None else f'<small>{ten["previous"]:.2f}% the day before</small>'
        cells.append(f'<span>10-year Treasury<b>{ten["value"]:.2f}%</b>{was}</span>')
    return f'<div class="sd-snap">{"".join(cells)}</div>' if cells else ""


def render_snapshot(conn, now: datetime) -> None:
    with card("brief-snapshot"):
        show('<p class="sd-card-title">Market snapshot</p>')
        show(snapshot_html(conn, now.astimezone(TZ).date()) or '<p class="sd-muted">No prices yet.</p>')
        render_status(conn, now)


def render_digest(conn) -> None:
    with card("brief-digest"):
        show('<p class="sd-card-title">Overnight</p>')
        digest = db.latest_digest(conn)
        if digest:
            show("".join(f'<p class="sd-body">{esc_block(p)}</p>' for p in digest["text"].splitlines() if p.strip()))
        else:
            show('<p class="sd-muted">The digest appears after the first nightly run.</p>')
