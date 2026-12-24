"""Practice: guess whether a hidden stock beat SPY over the next month of real, stored history."""
from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from desk import config, practice
from desk.ui import charts
from desk.ui.components import card, esc, fact_row, fmt_pct, market_head, matchup_legend, show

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
    right = says_beats == r.beat_spy
    verb = "beat" if r.beat_spy else "didn't beat"
    return (f'<div class="sd-verdict sd-verdict-{"gain" if right else "loss"}">'
            f'<p class="sd-big">{"Right" if right else "Wrong"}. {esc(r.ticker)} {verb} SPY.</p>'
            f'<p class="sd-sub">{fmt_pct(r.stock_return)} against {fmt_pct(r.spy_return)} for SPY, over the '
            f'{practice.NEXT} sessions to {esc(r.rows[-1]["date"])}</p></div>')


def _tally_html() -> str:
    t = st.session_state.get(_TALLY, _NEW_TALLY)
    rate = f"{t['right'] / t['played']:.0%}" if t["played"] else "—"
    return (fact_row("Right", f"{t['right']} of {t['played']}") + fact_row("Hit rate", rate)
            + fact_row("Streak", str(t["streak"]), value_sub=f"Best: {t['best']}"))


def _ticket(r: practice.Round, guessed: bool) -> None:
    with st.container(key="ticket"):
        if guessed:
            show(verdict_html(r, st.session_state[_GUESS]))
            st.button("Next round", key="practice-next", type="primary", on_click=_next, width="stretch")
        else:
            show('<p class="sd-muted">Your guess</p><p class="sd-big">Did it beat SPY?</p>')
            c_yes, c_no = st.columns(2)
            c_yes.button("Yes", key="yes-practice", on_click=_guess, args=(True,), width="stretch")
            c_no.button("No", key="no-practice", on_click=_guess, args=(False,), width="stretch")
    with card("practice-tally"):
        show('<p class="sd-card-title">This session</p>' + _tally_html())


def render(conn, now: datetime) -> None:
    if _ROUND not in st.session_state:
        today = now.astimezone(ZoneInfo(config.MARKET_TZ)).date()
        fresh = practice.new_round(conn, today, random.Random())
        if fresh is None:
            with card("practice-empty"):
                show('<p class="sd-title">Practice</p><p class="sd-body">Practice needs stored prices for SPY and at '
                     f'least one stock over {practice.SHOWN + practice.NEXT} sessions in a row. They build up with each '
                     'nightly run.</p>')
            return
        st.session_state[_ROUND] = fresh
    r: practice.Round = st.session_state[_ROUND]
    guessed = _GUESS in st.session_state
    name = r.ticker if guessed else "Mystery stock"

    main, side = st.columns([2.36, 1], gap="large")
    with main:
        show(market_head(r.ticker if guessed else "?", f"Practice: real prices, {practice.SHOWN} sessions shown",
                         "Did this stock beat SPY over the next month?"))
        if guessed:
            show(matchup_legend(name, r.rows, start=r.visible[-1]))
            st.altair_chart(charts.matchup_chart(r.rows, name, 300, decided_on=r.visible[-1]["date"]), width="stretch")
            show('<p class="sd-muted">The dashed line is where you guessed. Both lines are at 0% there, and the '
                 'changes above count from it.</p>')
        else:
            show(matchup_legend(name, r.visible, start=r.visible[0]))
            st.altair_chart(charts.matchup_chart(r.visible, name, 300, show_dates=False), width="stretch")
    with side:
        _ticket(r, guessed)
    show('<p class="sd-muted">Practice never touches your points or the paper portfolio, and resets when you reload. '
         'Expect a hit rate near a coin flip: a month of price history says little about the next one. Prices '
         'exclude dividends, and the stocks are ones you or the screener follow today, so past losers that '
         'dropped out are missing.</p>')
