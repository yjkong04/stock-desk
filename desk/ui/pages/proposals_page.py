"""An AI proposal written out in full, and the list of recent decisions. Used by the Play page."""
from __future__ import annotations

import json

import streamlit as st

from desk.ui.components import esc, esc_block, link, pill, show

STATUS_TEXT = {
    "approved": "Approved, fills at the next open",
    "filled": "Filled",
    "rejected": "Rejected",
    "expired": "Expired",
    "unfillable": "Couldn't fill",
}


def proposal_html(p) -> str:
    action = "Buy" if p["action"] == "buy" else "Sell"
    title = f"{action} {p['ticker']} · {p['size_pct'] * 100:.0f}% of portfolio"
    tags = []
    if p["late"]:
        tags.append(pill("Late: fills at the next open after you approve"))
    if p["incomplete_data"]:
        tags.append(pill("Incomplete data"))
    tags.append(pill(f"{str(p['confidence']).capitalize()} confidence"))
    evidence = "".join(f"<li>{link(e.get('url', ''), e.get('claim', ''))}</li>" for e in json.loads(p["evidence_json"]))
    risks = "".join(f"<li>{esc_block(r)}</li>" for r in json.loads(p["risks_json"]))
    adjusted = (f'<p class="sd-muted">Adjusted by the rules: {esc_block(p["rule_adjustment"])}</p>'
                if p["rule_adjustment"] else "")
    return (
        f'<p class="sd-card-title">{esc(title)}</p><div>{"".join(tags)}</div>'
        f'<p class="sd-body">{esc_block(p["thesis"])}</p>{adjusted}'
        f'<p class="sd-label">Evidence</p><ul class="sd-list">{evidence}</ul>'
        f'<p class="sd-label">Risks</p><ul class="sd-list sd-muted">{risks}</ul>'
        f'<p class="sd-label">What would make this wrong</p><p class="sd-muted">{esc_block(p["invalidation"])}</p>'
    )


def render_recent(conn) -> None:
    decided = conn.execute("SELECT ticker, action, status, decision_note FROM proposals "
                           "WHERE status != 'pending' ORDER BY id DESC LIMIT 20").fetchall()
    if decided:
        with st.expander("Recent decisions and notes"):
            for d in decided:
                note = f" · “{esc_block(d['decision_note'])}”" if d["decision_note"] else ""
                show(f'<p class="sd-muted">{esc(d["action"].capitalize())} {esc(d["ticker"])} · '
                     f'{esc(STATUS_TEXT.get(d["status"], d["status"]))}{note}</p>')
