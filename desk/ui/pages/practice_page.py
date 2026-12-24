"""Practice: guess whether a hidden stock beat SPY over the next month of real, stored history."""
from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from desk import config, practice
from desk.ui import charts
from desk.ui.components import esc, fmt_pct, matchup_legend, panel, show

_ROUND, _GUESS, _TALLY = "practice-round", "practice-guess", "practice-tally"
_NEW_TALLY = {"played": 0, "right": 0, "streak": 0, "best": 0}


def score_guess(tally: dict, right: bool) -> dict:
    streak = tally["streak"] + 1 if right else 0
    return {"played": tally["played"] + 1, "right": tally["right"] + right, "streak": streak,
            "best": max(tally["best"], streak)}


def _guess(says_beats: bool) -> None:
    if _GUESS in st.session_state:
        return  # a double click must not count twice
    st.session_state[_GUESS] = says_beats
    right = says_beats == st.session_state[_ROUND].beat_spy
    st.session_state[_TALLY] = score_guess(st.session_state.get(_TALLY, _NEW_TALLY), right)


def _next() -> None:
    st.session_state.pop(_ROUND, None)
    st.session_state.pop(_GUESS, None)


def verdict_html(r: practice.Round, says_beats: bool) -> str:
    """The result. Its sd-won or sd-lost class also turns the whole band green or red (theme.py)."""
    right = says_beats == r.beat_spy
    verb = "beat" if r.beat_spy else "didn't beat"
    return (f'<p class="sd-question sd-{"won" if right else "lost"}">{"Right" if right else "Wrong"}. '
            f'{esc(r.ticker)} {verb} SPY.</p>'
            f'<p class="sd-lede">{fmt_pct(r.stock_return)} against {fmt_pct(r.spy_return)} for SPY, over the '
            f'{practice.NEXT} sessions to {esc(r.rows[-1]["date"])}.</p>')


def _tally() -> None:
    t = st.session_state.get(_TALLY, _NEW_TALLY)
    rate = f"{t['right'] / t['played']:.0%}" if t["played"] else "—"
    show('<div class="sd-chips">'
         f'<span>Right <b>{t["right"]} of {t["played"]}</b></span><span>Hit rate <b>{rate}</b></span>'
         f'<span>Streak <b>{t["streak"]}</b></span><span>Best <b>{t["best"]}</b></span></div>')


def _current_round(conn, now: datetime) -> practice.Round | None:
    if _ROUND not in st.session_state:
        today = now.astimezone(ZoneInfo(config.MARKET_TZ)).date()
        fresh = practice.new_round(conn, today, random.Random())
        if fresh is None:
            return None
        st.session_state[_ROUND] = fresh
    return st.session_state[_ROUND]


def render_hero(conn, now: datetime) -> None:
    r = _current_round(conn, now)
    if r is None:
        show('<p class="sd-question">Not enough history yet</p><p class="sd-lede">Practice needs stored prices for SPY '
             f'and at least one stock over {practice.SHOWN + practice.NEXT} sessions in a row. They build up with each '
             'nightly run.</p>')
        return
    guessed = _GUESS in st.session_state
    left, right = st.columns([1.1, 1], gap="large")
    with left:
        if guessed:
            show(verdict_html(r, st.session_state[_GUESS]))
            st.button("Next round", key="practice-next", type="primary", on_click=_next, width="stretch")
        else:
            show('<p class="sd-question">Will it beat SPY next month?</p><p class="sd-lede">You see '
                 f'{practice.SHOWN} sessions of a real stock\'s prices, with its name hidden. Guess what came next.</p>')
            buttons = st.container(horizontal=True)
            buttons.button("Yes", key="yes-practice", on_click=_guess, args=(True,), width="stretch",
                         help="Yes, it beat SPY")
            buttons.button("No", key="no-practice", on_click=_guess, args=(False,), width="stretch", help="No, it didn't")
        _tally()
    with right, panel("practice"):
        name = r.ticker if guessed else "Mystery stock"
        if guessed:
            show(matchup_legend(name, r.rows, start=r.visible[-1]))
            st.altair_chart(charts.matchup_chart(r.rows, name, 330, decided_on=r.visible[-1]["date"]), width="stretch")
            show('<p class="sd-muted">The dashed line is where you guessed. Both lines are 100 there, and the '
                 'changes above count from it.</p>')
        else:
            show(matchup_legend(name, r.visible, start=r.visible[0]))
            st.altair_chart(charts.matchup_chart(r.visible, name, 330, show_dates=False), width="stretch")


def render(conn, now: datetime) -> None:
    show('<p class="sd-muted">Practice never touches your points or the paper portfolio, and resets when you reload. '
         'Expect a hit rate near a coin flip: a month of price history says little about the next one. Prices '
         'exclude dividends, and the stocks are ones you or the screener follow today, so past losers that '
         'dropped out are missing.</p>')
