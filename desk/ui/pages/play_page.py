"""Play: tonight's AI calls as Yes/No markets, your picks in play, and the latest results.

Picking Yes approves the AI's proposal and picking No rejects it, through portfolio.decide -- the same
decision as before the redesign. Scoring lives in desk/game.py; this module only displays it."""
from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from desk import clock, config, game, portfolio, scorecard
from desk.ui import charts
from desk.ui.components import (card, esc, esc_block, fmt_date, fmt_money, fmt_pct, fmt_points, matchup_legend, pill,
                                show, tag)
from desk.ui.pages import brief, proposals_page

TZ = ZoneInfo(config.MARKET_TZ)


def question(p) -> str:
    return f"Will {p['ticker']} {'beat' if p['action'] == 'buy' else 'trail'} SPY?"


def side_label(action: str, backed: bool) -> str:
    if not backed:
        return "No, it won't"
    return "Yes, it beats SPY" if action == "buy" else "Yes, it trails SPY"


def record_text(record: game.Record, confidence: str) -> str:
    """The AI's own track record, in place of the odds a real prediction market would show."""
    if record.rate is None:
        return (f"{confidence.capitalize()} confidence. No hit rate yet: {record.total} of the "
                f"{game.MIN_RECORD} settled calls needed.")
    return (f"{confidence.capitalize()} confidence. Past calls like this were right {record.rate:.0%} of the time "
            f"after 1 week ({record.right} of {record.total}).")


def score_html(picks: pd.DataFrame, equity: dict | None) -> str:
    points = int(picks["points"].sum())
    rank = game.rank_for(points)
    current, best = game.streaks(picks)
    if rank.next_at is None:
        progress, goal = 1.0, "Top rank reached"
    else:
        progress = min(1.0, max(0.0, (points - rank.floor) / (rank.next_at - rank.floor)))
        goal = f"{rank.next_at - points} points to {rank.next_name}"
    accuracy = f"{picks['correct'].mean():.0%}" if len(picks) else "—"
    settled = f"{len(picks)} result{'' if len(picks) == 1 else 's'} so far" if len(picks) else "Nothing settled yet"
    if equity is None:
        race, race_sub, race_tone = "—", "Starts after the first run", ""
    else:
        gap = (equity["portfolio_value"] - equity["spy_value"]) / equity["start"]
        race, race_sub, race_tone = fmt_pct(gap), "Paper portfolio vs SPY", "sd-gain" if gap >= 0 else "sd-loss"
    return (
        '<div class="sd-score">'
        f'<div><p class="sd-label">{esc(rank.name)}</p><p class="sd-hero">{fmt_points(points)} pts</p>'
        f'<div class="sd-track"><div class="sd-fill" style="width:{progress * 100:.0f}%"></div></div>'
        f'<p class="sd-sub">{esc(goal)}</p></div>'
        f'<div><p class="sd-label">Streak</p><p class="sd-hero">{current}</p><p class="sd-sub">Best: {best}</p></div>'
        f'<div><p class="sd-label">Picks right</p><p class="sd-hero">{accuracy}</p><p class="sd-sub">{settled}</p></div>'
        f'<div><p class="sd-label">You vs the market</p><p class="sd-hero {race_tone}">{race}</p>'
        f'<p class="sd-sub">{race_sub}</p></div></div>'
    )


def _latest_equity(conn) -> dict | None:
    row = conn.execute("SELECT portfolio_value, spy_value FROM equity ORDER BY date DESC LIMIT 1").fetchone()
    return None if row is None else {**dict(row), "start": portfolio.starting_capital(conn)}


def ticket_facts(conn, p, backed: bool, today: date) -> list[tuple[str, str]]:
    """What the pick does, spelled out before it is locked in."""
    if not backed:
        trade = "No paper trade"
    else:
        equity = _latest_equity(conn)
        value = equity["portfolio_value"] if equity else portfolio.starting_capital(conn)
        trade = f"{p['action'].capitalize()} up to {fmt_money(p['size_pct'] * value, cents=False)} at the next open"
    rows = [("Paper trade", trade)]
    for c in game.checkpoints(date.fromisoformat(p["as_of_date"])):
        rows.append((f"{game.HORIZON_LABELS[c.horizon].capitalize()}, {fmt_date(c.settles_on, today)}",
                     f"+{c.points} if right, −{c.points} if wrong"))
    return rows


def _lock_in(conn, proposal_id: int, backed: bool) -> None:
    p = conn.execute("SELECT ticker, action FROM proposals WHERE id=?", (proposal_id,)).fetchone()
    note = st.session_state.get(f"note-{proposal_id}")
    try:
        portfolio.decide(conn, proposal_id, approve=backed, note=note, now=clock.utcnow())
        st.session_state["play-toast"] = f"{p['ticker']}: {side_label(p['action'], backed)}. Locked in."
    except ValueError:
        st.session_state["play-toast"] = "This call was already decided."


@st.dialog("Your pick")
def _ticket(conn, proposal_id: int, backed: bool, today: date) -> None:
    p = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
    level = "gain" if backed else "loss"
    show(f'<p class="sd-question">{esc(question(p))}</p>'
         f'<p style="margin-top:8px">{tag(level, side_label(p["action"], backed))}</p>')
    show("".join(f'<div class="sd-row"><span>{esc(k)}</span><span class="sd-end">{esc(v)}</span></div>'
                 for k, v in ticket_facts(conn, p, backed, today)))
    show(f'<p class="sd-label">The AI says it would be wrong if</p><p class="sd-muted">{esc_block(p["invalidation"])}</p>')
    st.text_input("Why? (optional)", key=f"note-{proposal_id}", placeholder="One line on your reasoning")
    if st.button("Lock in pick", key=f"lock-{proposal_id}", type="primary", width="stretch",
                 on_click=_lock_in, args=(conn, proposal_id, backed)):
        st.rerun()  # closes the dialog and refreshes the page behind it
    show('<p class="sd-muted">Locked picks can\'t be changed. This is paper money and a personal experiment, '
         'not investment advice.</p>')


def caveats_html(p) -> str:
    """The warnings that must be readable without opening anything: data problems and the first risk."""
    flags = [text for on, text in ((p["incomplete_data"], "Incomplete data"), (p["late"], "Late call"),
                                   (p["rule_adjustment"], "Size cut by the rules")) if on]
    risks = json.loads(p["risks_json"])
    risk = f'<p class="sd-clamp"><b>Risk:</b> {esc_block(risks[0])}</p>' if risks else ""
    return "".join(pill(f) for f in flags) + risk


def _market_card(conn, p, outcomes: pd.DataFrame, today: date) -> None:
    with card(f"market-{p['id']}"):
        side = "Buy" if p["action"] == "buy" else "Sell"
        show(f'<div class="sd-market"><div class="sd-tile">{esc(p["ticker"])}</div><div>'
             f'<p class="sd-eyebrow">AI call: {side} {p["size_pct"] * 100:.0f}% of portfolio</p>'
             f'<p class="sd-question">{esc(question(p))}</p></div></div>')
        rows = game.matchup(conn, p["ticker"], today)
        if rows:
            show(matchup_legend(p["ticker"], rows))
            st.altair_chart(charts.matchup_chart(rows, p["ticker"]), width="stretch", key=f"matchup-{p['id']}")
        else:
            show('<p class="sd-muted">No shared price history with SPY yet.</p>')
        show(f'<p class="sd-clamp">{esc_block(p["thesis"])}</p>')
        if caveats := caveats_html(p):
            show(caveats)
        show(f'<p class="sd-muted">{esc(record_text(game.ai_record(outcomes, p["confidence"]), p["confidence"]))}</p>')
        c_yes, c_no = st.columns(2)
        if c_yes.button("Yes", key=f"yes-{p['id']}", width="stretch", help=side_label(p["action"], True)):
            _ticket(conn, p["id"], True, today)
        if c_no.button("No", key=f"no-{p['id']}", width="stretch", help=side_label(p["action"], False)):
            _ticket(conn, p["id"], False, today)
        with st.expander("Evidence and risks"):
            show(proposals_page.proposal_html(p))


def _go_to_practice() -> None:
    st.session_state["page"] = "Practice"


def _open_calls(conn, today: date) -> None:
    pending = conn.execute("SELECT * FROM proposals WHERE status='pending' ORDER BY id DESC").fetchall()
    show(f'<p class="sd-question">Open calls{f" ({len(pending)})" if pending else ""}</p>')
    if not pending:
        with card("play-empty"):
            show('<p class="sd-body">No open calls. New ones arrive after the nightly run, when the AI sees '
                 'something worth changing.</p>')
            st.button("Play a practice round", key="to-practice", type="primary", on_click=_go_to_practice)
        return
    outcomes = scorecard.outcome_frame(conn)
    for i in range(0, len(pending), 2):
        for column, p in zip(st.columns(2), pending[i:i + 2]):
            with column:
                _market_card(conn, p, outcomes, today)


def in_play_html(pick: dict, today: date) -> str:
    if pick["winning"] is None:
        standing = tag("muted", "No price yet")
    else:
        standing = tag("gain" if pick["winning"] else "loss", "Winning" if pick["winning"] else "Losing")
    edge = "" if pick["edge"] is None else f"The AI's call is {fmt_pct(pick['edge'])} vs SPY. "
    trade = "" if not pick["backed"] else f"{proposals_page.STATUS_TEXT[pick['status']]}. "
    checkpoint = pick["next"]
    # A result can only be measured once both closing prices are stored, so a missing price leaves it overdue.
    when = "Next result" if checkpoint.settles_on >= today else "Waiting for prices, was due"
    return (f'<div class="sd-row"><span><b>{esc(question(pick))}</b> {"Yes" if pick["backed"] else "No"}'
            f'<small>{esc(trade + edge)}{when} {esc(fmt_date(checkpoint.settles_on, today))}</small></span>'
            f'<span class="sd-end">{standing}<small>{checkpoint.points} pts at stake</small></span></div>')


def result_html(r) -> str:
    points = tag("gain" if r["correct"] else "loss",
                 f"{'Right' if r['correct'] else 'Wrong'} {fmt_points(r['points'])}")
    return (f'<div class="sd-row"><span><b>{esc(question(r))}</b> {"Yes" if r["backed"] else "No"}'
            f'<small>After {game.HORIZON_LABELS[r["horizon"]]}, the AI\'s call was {fmt_pct(r["excess"])} vs SPY'
            f'</small></span><span class="sd-end">{points}</span></div>')


def render(conn, now: datetime) -> None:
    today = now.astimezone(TZ).date()
    if message := st.session_state.pop("play-toast", None):
        st.toast(message)
    picks = game.settled_picks(conn)
    with card("play-score"):
        show(score_html(picks, _latest_equity(conn)))
    brief.render_status(conn, now)

    _open_calls(conn, today)

    left, right = st.columns(2)
    with left, card("play-open"):
        show('<p class="sd-card-title">Your picks in play</p>')
        live = game.open_picks(conn, today)
        show("".join(in_play_html(p, today) for p in live[:8]) or
             '<p class="sd-muted">Lock in a pick and follow it here until it settles.</p>')
        if len(live) > 8:
            with st.expander(f"{len(live) - 8} more"):
                show("".join(in_play_html(p, today) for p in live[8:]))
    with right, card("play-results"):
        show('<p class="sd-card-title">Latest results</p>')
        show("".join(result_html(r) for r in picks.iloc[::-1].head(8).to_dict("records")) or
             '<p class="sd-muted">The first result lands one week after your first pick.</p>')

    brief.render_digest(conn)
    proposals_page.render_recent(conn)
    with st.expander("How scoring works"):
        show('<p class="sd-body">Each AI call is a claim that a stock will beat SPY (a buy) or trail SPY (a sell). '
             'Yes approves the call and makes the paper trade. No rejects it. Results are measured from the open '
             'after the call to the close 1 week, 1 month and 3 months later, on price alone.</p>'
             '<p class="sd-body">Right and wrong are worth the same (10, 20 and 30 points), and No scores the same '
             'as Yes. Guessing averages zero, so a rising total has to come from judgement or luck. With few '
             'results, assume luck.</p>')
