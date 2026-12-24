"""Scorecard: do the AI's calls, and your filtering of them, beat SPY?"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import scorecard
from desk.ui.components import MINUS, card, fmt_pct, label_with_help, show
from desk.ui.glossary import GLOSSARY

HORIZON_LABELS = {"1w": "1 week", "1m": "1 month", "3m": "3 months"}


def render(conn, now: datetime) -> None:
    show('<p class="sd-body">Every proposal is tracked, including ones you rejected or let expire, and compared '
         'with simply holding SPY over the same stretch. For a sell, beating SPY means the stock did worse than SPY.</p>')
    df = scorecard.outcome_frame(conn)
    if df.empty:
        with card("score-empty"):
            show('<p class="sd-muted">Results show up one week after the first proposals, once there is a real '
                 'outcome to measure.</p>')
        return
    h = st.segmented_control("Horizon", list(HORIZON_LABELS), default="1m", key="score-horizon",
                             format_func=HORIZON_LABELS.__getitem__, label_visibility="collapsed") or "1m"
    s = scorecard.summarize(df, h)
    table = pd.DataFrame({
        "Group": s["group"],
        "Calls": s["calls"],
        "Average vs SPY": [fmt_pct(v) if pd.notna(v) else MINUS for v in s["avg_vs_spy"]],
        "Beat SPY": [f"{v:.0%}" if pd.notna(v) else MINUS for v in s["beat_spy_rate"]],
    })
    with card("score-table"):
        st.dataframe(table, hide_index=True, use_container_width=True, column_config={
            "Average vs SPY": st.column_config.Column(help=GLOSSARY["avg_vs_spy"]),
            "Beat SPY": st.column_config.Column(help=GLOSSARY["beat_spy"]),
        })
        show('<p class="sd-muted">Small samples are noisy. Treat anything under about 20 calls as a hint, not a result.</p>')

    brier = scorecard.calibration_score(df, h)
    if brier is not None:
        with card("score-calibration"):
            show(f'<p class="sd-body">{label_with_help("Calibration (Brier score)", "brier_score")}: <b>{brier:.3f}</b> '
                 '(0 = perfectly calibrated, 0.25 = no better than a coin flip). Treats "high/medium/low '
                 'confidence" as an implied probability of beating SPY and checks it against what happened.</p>')
