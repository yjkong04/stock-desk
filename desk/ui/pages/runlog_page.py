"""Run log: every run, its status, and per-ticker errors."""
from __future__ import annotations

from datetime import datetime

import streamlit as st

from desk import clock
from desk.ui.components import card, esc, esc_block, fmt_time, show, tag

LEVEL = {"ok": "gain", "partial": "warn", "failed": "loss", "running": "muted", "skipped": "muted"}


def render(conn, now: datetime) -> None:
    runs = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 30").fetchall()
    if not runs:
        with card("runlog-empty"):
            show('<p class="sd-muted">No runs yet.</p>')
        return
    for r in runs:
        with st.container(key=f"row-off-run-{r['id']}"):
            started = clock.parse(r["started_at"])
            tickers = conn.execute("SELECT * FROM run_tickers WHERE run_id=? ORDER BY ticker", (r["id"],)).fetchall()
            show(f'<div class="sd-row"><span><b>{esc(r["kind"].capitalize())} run for {esc(r["as_of_date"])}</b>'
                 f'<small>Started {fmt_time(started)}</small></span>'
                 f'<span class="sd-end">{tag(LEVEL.get(r["status"], "muted"), r["status"].capitalize())}</span></div>')
            if r["notes"]:
                show(f'<p class="sd-muted">{esc_block(r["notes"])}</p>')
            for t in tickers:
                detail = f" · {esc_block(t['error'])}" if t["error"] else ""
                show(f'<p class="sd-muted">{esc(t["ticker"])}: {esc(t["status"])}{detail}</p>')
