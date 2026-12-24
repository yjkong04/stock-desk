"""Scorecard: the leaderboard, then the evidence: do the AI's calls, and your filtering of them, beat SPY?"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import game, scorecard
from desk.ui import charts
from desk.ui.components import MINUS, card, esc, fmt_pct, fmt_points, label_with_help, show


FACES = {"You": "You", "Backs every AI call": "AI", "Passes on every AI call": "No", "Coin flip, on average": "½"}


def ranking_html(rows: list[dict], key: str, fmt) -> str:
    """One leaderboard column: place, player and the number it is ranked by. Ties go to you."""
    ranked = sorted(rows, key=lambda r: (-r[key], r["name"] != "You"))
    return "".join(
        f'<div class="sd-place{" sd-place-you" if r["name"] == "You" else ""}"><span>{i}</span>'
        f'<span class="sd-face">{FACES[r["name"]]}</span><span>{esc(r["name"])}</span><span>{fmt(r[key])}</span></div>'
        for i, r in enumerate(ranked, 1))


def option_html(name: str, calls: int, beat: float, average: float) -> str:
    """A group of calls as a market row: name with a bar as long as the hit rate, and the rate in a pill."""
    if not calls or pd.isna(beat):
        return (f'<div class="sd-option"><span>{esc(name)}<br><small>No results yet</small></span>'
                f'<span class="sd-chance">{MINUS}</span></div>')
    return (f'<div class="sd-option"><span>{esc(name)}<div class="sd-bar" style="width:{beat * 100:.0f}%"></div></span>'
            f'<small>{fmt_pct(average)} on average, {calls} call{"" if calls == 1 else "s"}</small>'
            f'<span class="sd-chance">{beat:.0%}</span></div>')


def _race(picks: pd.DataFrame) -> None:
    runs = game.points_over_time(picks)
    you, ai = int(runs["You"].iloc[-1]), int(runs["Backs every AI call"].iloc[-1])
    show('<div class="sd-head"><div class="sd-tile">PTS</div><div><p class="sd-label">Scorecard</p>'
         '<p class="sd-title">Are you beating the AI?</p></div></div>')
    show(f'<div class="sd-legend"><span><span class="sd-key sd-key-stock"></span>You <b>{fmt_points(you)} pts</b></span>'
         f'<span><span class="sd-key sd-key-spy"></span>Backs every AI call <b>{fmt_points(ai)} pts</b></span></div>')
    st.altair_chart(charts.points_chart(runs), width="stretch")
    show(f'<p class="sd-muted">Everyone is scored on the same {len(picks)} results from calls you decided. If you '
         'can\'t beat "Backs every AI call", your filtering isn\'t adding anything yet. With few results, a gap can '
         'be luck.</p>')


def _leaderboard(picks: pd.DataFrame, df: pd.DataFrame) -> None:
    show('<p class="sd-title" style="margin-top:14px !important">Leaderboard</p>')
    rows = game.leaderboard(picks)
    points, right, ai = st.columns(3, gap="large")
    with points:
        show('<p class="sd-card-title">Points</p>' + ranking_html(rows, "points", fmt_points))
    with right:
        show('<p class="sd-card-title">Picks right</p>' + ranking_html(rows, "accuracy", "{:.0%}".format))
    with ai:
        weekly = {c: game.ai_record(df, c) for c in ("high", "medium", "low")}
        show('<p class="sd-card-title">AI calls right after 1 week</p>' + "".join(
            f'<div class="sd-place"><span></span><span>{c.capitalize()} confidence</span>'
            f'<span>{f"{r.right} of {r.total}" if r.total else MINUS}</span></div>' for c, r in weekly.items()))


def render(conn, now: datetime) -> None:
    picks, df = game.settled_picks(conn), scorecard.outcome_frame(conn)
    if picks.empty:
        with card("score-leaderboard"):
            show('<p class="sd-title">Scorecard</p><p class="sd-muted">Your first pick settles after one week. Then you '
                 'get ranked against simple rivals playing the same calls.</p>')
    else:
        _race(picks)
        _leaderboard(picks, df)
    if df.empty:
        with card("score-empty"):
            show('<p class="sd-muted">Results show up one week after the first proposals, once there is a real '
                 'outcome to measure.</p>')
        return

    title, horizon = st.columns([2, 1], vertical_alignment="center")
    with title:
        show('<p class="sd-title">How often calls beat SPY</p>')
    with horizon, st.container(horizontal_alignment="right"):
        h = st.segmented_control("Horizon", list(game.HORIZON_LABELS), default="1m", key="range-score",
                                 format_func=game.HORIZON_LABELS.__getitem__, label_visibility="collapsed",
                                 persist_state="session") or "1m"
    groups = [option_html(r["group"], r["calls"], r["beat_spy_rate"], r["avg_vs_spy"])
              for r in scorecard.summarize(df, h).to_dict("records")]
    left, right = st.columns(2)
    with left, card("score-decisions"):
        show('<p class="sd-card-title">By what you did</p>' + "".join(groups[:4]))
    with right, card("score-confidence"):
        show('<p class="sd-card-title">By the AI\'s confidence</p>' + "".join(groups[4:]))
        brier = scorecard.calibration_score(df, h)
        if brier is not None:
            show(f'<p class="sd-muted">{label_with_help("Calibration (Brier score)", "brier_score")}: <b>{brier:.3f}</b>. '
                 '0 is perfect and 0.25 is no better than a coin flip. It reads the AI\'s confidence as a chance of '
                 'beating SPY and checks it against what happened.</p>')
    show('<p class="sd-muted">Every proposal is tracked, including ones you rejected or let expire, and compared with '
         'simply holding SPY over the same stretch. For a sell, beating SPY means the stock did worse than SPY. Small '
         'samples are noisy: treat anything under about 20 calls as a hint, not a result.</p>')
