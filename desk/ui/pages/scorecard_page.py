"""Scorecard: the leaderboard, then the evidence: do the AI's calls, and your filtering of them, beat SPY?"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import game, scorecard
from desk.ui.components import MINUS, card, esc, fmt_pct, fmt_points, label_with_help, show
from desk.ui.glossary import GLOSSARY


def leaderboard_html(rows: list[dict]) -> str:
    """One bar per player around a shared zero line, so points lost point the other way."""
    low, high = min(0, *(r["points"] for r in rows)), max(0, *(r["points"] for r in rows))
    span = (high - low) or 1
    lanes = []
    for i, r in enumerate(rows, 1):
        left, width = (min(0, r["points"]) - low) / span, abs(r["points"]) / span
        lanes.append(
            f'<div class="sd-lane{" sd-lane-you" if r["name"] == "You" else ""}">'
            f'<span>{i}. {esc(r["name"])}<small>{r["accuracy"]:.0%} right</small></span>'
            f'<span class="sd-lane-road"><span class="sd-lane-bar" style="left:min({left * 100:.1f}%, calc(100% - 4px));'
            f'width:{width * 100:.1f}%"></span></span>'
            f'<span class="sd-lane-end">{fmt_points(r["points"])} pts</span></div>')
    return f'<div class="sd-race">{"".join(lanes)}</div>'


def headline(rows: list[dict]) -> str:
    """States the comparison that matters: you against simply backing every call."""
    points = {r["name"]: r["points"] for r in rows}
    gap = points["You"] - points["Backs every AI call"]
    if gap == 0:
        return "You're level with the AI"
    return f"You're {abs(gap)} points {'ahead of' if gap > 0 else 'behind'} the AI"


def render_hero(conn, now: datetime) -> None:
    picks = game.settled_picks(conn)
    if picks.empty:
        show('<p class="sd-title">Scorecard</p><p class="sd-lede">Your first pick settles after one week. Then you get '
             'ranked against simple rivals playing the same calls.</p>')
        return
    rows = game.leaderboard(picks)
    show(f'<p class="sd-title">{headline(rows)}</p><p class="sd-lede">Everyone is scored on the same {len(picks)} '
         'results from calls you decided. If you can\'t beat "Backs every AI call", your filtering isn\'t adding '
         'anything yet. With few results, a gap can be luck.</p>')
    show(leaderboard_html(rows))


def render(conn, now: datetime) -> None:
    show('<p class="sd-body">Every proposal is tracked, including ones you rejected or let expire, and compared '
         'with simply holding SPY over the same stretch. For a sell, beating SPY means the stock did worse than SPY.</p>')
    df = scorecard.outcome_frame(conn)
    if df.empty:
        with card("score-empty"):
            show('<p class="sd-muted">Results show up one week after the first proposals, once there is a real '
                 'outcome to measure.</p>')
        return
    h = st.segmented_control("Horizon", list(game.HORIZON_LABELS), default="1m", key="score-horizon",
                             format_func=game.HORIZON_LABELS.__getitem__, label_visibility="collapsed", persist_state="session") or "1m"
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
