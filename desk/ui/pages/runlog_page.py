"""Run log: every run, its status, and per-ticker errors."""
from __future__ import annotations

from datetime import datetime

from desk import clock
from desk.ui.components import card, esc, esc_block, fmt_time, show, status_dot

LEVEL = {"ok": "gain", "partial": "warn", "failed": "loss", "running": "muted", "skipped": "muted"}


def render(conn, now: datetime) -> None:
    runs = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 30").fetchall()
    if not runs:
        with card("runlog-empty"):
            show('<p class="sd-muted">No runs yet.</p>')
        return
    for r in runs:
        with card(f"run-{r['id']}"):
            started = clock.parse(r["started_at"])
            show(status_dot(LEVEL.get(r["status"], "muted"),
                            f"{r['kind'].capitalize()} run for {r['as_of_date']}, started {fmt_time(started)}: {r['status']}"))
            if r["notes"]:
                show(f'<p class="sd-muted">{esc_block(r["notes"])}</p>')
            for t in conn.execute("SELECT * FROM run_tickers WHERE run_id=? ORDER BY ticker", (r["id"],)).fetchall():
                detail = f" · {esc_block(t['error'])}" if t["error"] else ""
                show(f'<p class="sd-muted">{esc(t["ticker"])}: {esc(t["status"])}{detail}</p>')
