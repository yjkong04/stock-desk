"""Play: open AI calls as Yes/No markets with a ticket beside them, then your picks in play and latest results.

Picking Yes approves the AI's proposal and picking No rejects it, through portfolio.decide -- the same
decision as before the redesign. Scoring lives in desk/game.py; this module only displays it."""
from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from streamlit.navigation.page import Page

from desk import clock, config, game, portfolio, scorecard
from desk.ui import charts
from desk.ui.components import (card, esc, esc_block, fmt_date, fmt_money, fmt_pct, fmt_points, market_head,
                                matchup_legend, pill, show, tag)
from desk.ui.pages import brief, proposals_page

TZ = ZoneInfo(config.MARKET_TZ)
SESSIONS = {"1M": 21, "3M": 63, "1Y": 252}  # trading sessions, not calendar days
PRACTICE_LINK: Page | None = None  # the Practice st.Page, set by app.py, which owns the navigation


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
        f'<div class="sd-payout"><span>{esc(rank.name)}<br>{esc(goal)}</span><b class="sd-total">'
        f'{fmt_points(points)} pts</b></div>'
        f'<div class="sd-track"><div class="sd-fill" style="width:{progress * 100:.0f}%"></div></div>'
        f'<div class="sd-row" style="margin-top:8px"><span>Streak<small>One-week results in a row</small></span>'
        f'<span class="sd-end"><b>{current}</b><small>Best: {best}</small></span></div>'
        f'<div class="sd-row"><span>Picks right<small>{settled}</small></span><b class="sd-end">{accuracy}</b></div>'
        f'<div class="sd-row"><span>You vs the market<small>{race_sub}</small></span>'
        f'<b class="sd-end {race_tone}">{race}</b></div>'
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


def caveats_html(p) -> str:
    """The warnings that must be readable without opening anything: data problems and the first risk."""
    flags = [text for on, text in ((p["incomplete_data"], "Incomplete data"), (p["late"], "Late call"),
                                   (p["rule_adjustment"], "Size cut by the rules")) if on]
    risks = json.loads(p["risks_json"])
    risk = f'<p class="sd-clamp"><b>Risk:</b> {esc_block(risks[0])}</p>' if risks else ""
    return "".join(pill(f) for f in flags) + risk


def _choose(proposal_id: int, side: str) -> None:
    """A Yes or No beside a call opens it: the chart and the ticket switch to that call."""
    st.session_state["play-call"] = proposal_id
    st.session_state[f"side-{proposal_id}"] = side


def _selected(pending: list):
    """The call on the page: the last one clicked, or the newest while nothing is chosen or it was just locked in."""
    return next((p for p in pending if p["id"] == st.session_state.get("play-call")), pending[0])


def _market(conn, p, outcomes: pd.DataFrame, today: date) -> None:
    """The open call as a market page: question, stock against SPY, and everything the call rests on."""
    side = "buy" if p["action"] == "buy" else "sell"
    show(market_head(p["ticker"], f"AI call: {side} {p['size_pct'] * 100:.0f}% of the paper portfolio", question(p)))
    chosen = st.session_state.get("range-play") or "3M"
    rows = game.matchup(conn, p["ticker"], today, SESSIONS[chosen])
    if rows:
        show(matchup_legend(p["ticker"], rows))
        st.altair_chart(charts.matchup_chart(rows, p["ticker"], 230), width="stretch", key=f"matchup-{p['id']}")
    else:
        show('<p class="sd-muted">No shared price history with SPY yet.</p>')
    note, ranges = st.columns([2.4, 1], vertical_alignment="center")
    with note:
        show(f'<p class="sd-muted">{esc(record_text(game.ai_record(outcomes, p["confidence"]), p["confidence"]))}</p>')
    with ranges, st.container(horizontal_alignment="right"):
        st.segmented_control("Range", list(SESSIONS), default="3M", key="range-play", required=True,
                             label_visibility="collapsed", persist_state="session")
    show(f'<p class="sd-body"><b>The AI\'s case.</b> {esc_block(p["thesis"])}</p>')
    if caveats := caveats_html(p):
        show(caveats)
    with st.container(key="play-digest"), st.expander("Evidence and risks"):
        show(proposals_page.proposal_html(p))


def _call_rows(conn, pending: list, selected_id: int, today: date) -> None:
    widths = [2.2, 1.2, 1, 1]
    with st.container(key="row-head"):
        head = st.columns(widths)
        with head[0]:
            show(f'<p class="sd-cols">Open calls ({len(pending)})</p>')
        with head[1]:
            show('<p class="sd-cols">3 months vs SPY</p>')
    for p in pending:
        with st.container(key=f"row-{'on' if p['id'] == selected_id else 'off'}-{p['id']}"):
            name, gap, c_yes, c_no = st.columns(widths, vertical_alignment="center")
            with name:
                side = "Buy" if p["action"] == "buy" else "Sell"
                show(f'<p class="sd-row-name">{esc(question(p))}<small>{side} {p["size_pct"] * 100:.0f}%, '
                     f'{esc(p["confidence"])} confidence</small></p>')
            with gap:
                rows = game.matchup(conn, p["ticker"], today, SESSIONS["3M"])
                show(f'<p class="sd-big">{fmt_pct((rows[-1]["stock"] - rows[-1]["spy"]) / 100) if rows else "—"}</p>')
            c_yes.button("Yes", key=f"yes-{p['id']}", width="stretch", on_click=_choose, args=(p["id"], "Yes"))
            c_no.button("No", key=f"no-{p['id']}", width="stretch", on_click=_choose, args=(p["id"], "No"))


def _ticket(conn, p, today: date) -> None:
    """The order ticket. Nothing happens until Lock in pick."""
    with st.container(key="ticket"):
        show(f'<p class="sd-muted">{esc(question(p))}</p>')
        # Kept per call: when this call is decided in another window, the page moves on to the next one, and a
        # shared choice would carry over to a stock nobody picked.
        with st.container(key="ticket-side"):
            side = st.pills("Your pick", ["Yes", "No"], key=f"side-{p['id']}", label_visibility="collapsed",
                            width="stretch", persist_state="session")
        if side is None:
            show('<p class="sd-muted">Pick Yes or No to see what is at stake. Looking costs nothing.</p>')
            return
        backed = side == "Yes"
        show(f'<div class="sd-ticket-q sd-side-{"yes" if backed else "no"}"><div class="sd-tile">{esc(p["ticker"])}</div>'
             f'<p class="sd-big">{esc(side_label(p["action"], backed))}</p></div>')
        st.text_input("Why? (optional)", key=f"note-{p['id']}", placeholder="One line on your reasoning",
                      persist_state="session")
        lines = []
        for label, value in ticket_facts(conn, p, backed, today):
            name, _, day = label.partition(", ")
            when = f"<small>{esc(day)}</small>" if day else ""
            lines.append(f'<div class="sd-row"><span>{esc(name)}{when}</span><span class="sd-end">{esc(value)}</span></div>')
        show("".join(lines))
        most = sum(game.POINTS.values())
        show(f'<div class="sd-payout"><span>If right all three times<br>−{most} if wrong each time</span><b>+{most} pts</b></div>')
        show(f'<p class="sd-muted"><b>The AI says it would be wrong if:</b> {esc_block(p["invalidation"])}</p>')
        st.button("Lock in pick", key=f"lock-{p['id']}", type="primary", width="stretch", on_click=_lock_in,
                  args=(conn, p["id"], backed))
        show('<p class="sd-muted">Locked picks can\'t be changed. Paper money, not investment advice.</p>')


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


def _sidebar(conn, picks: pd.DataFrame, now: datetime) -> None:
    with card("play-score"):
        show('<p class="sd-card-title">Your score</p>')
        show(score_html(picks, _latest_equity(conn)))
    brief.render_snapshot(conn, now)


def render(conn, now: datetime) -> None:
    today = now.astimezone(TZ).date()
    if message := st.session_state.pop("play-toast", None):
        st.toast(message)
    picks = game.settled_picks(conn)
    pending = conn.execute("SELECT * FROM proposals WHERE status='pending' ORDER BY id DESC").fetchall()

    main, side = st.columns([2.36, 1], gap="large")
    with main:
        if pending:
            p = _selected(pending)
            _market(conn, p, scorecard.outcome_frame(conn), today)
            _call_rows(conn, pending, p["id"], today)
        else:
            with card("play-empty"):
                show('<p class="sd-title">No open calls</p><p class="sd-body">New ones arrive after the nightly run, '
                     'when the AI sees something worth changing.</p>')
                if st.button("Play a practice round", key="to-practice", type="primary") and PRACTICE_LINK:
                    st.switch_page(PRACTICE_LINK)
    with side:
        if pending:
            _ticket(conn, _selected(pending), today)
        _sidebar(conn, picks, now)

    left, right = st.columns(2)
    with left, card("play-open"):
        show('<p class="sd-card-title">Your picks in play</p>')
        live = game.open_picks(conn, today)
        show("".join(in_play_html(p, today) for p in live[:5]) or
             '<p class="sd-muted">Lock in a pick and follow it here until it settles.</p>')
        if len(live) > 5:
            with st.expander(f"{len(live) - 5} more"):
                show("".join(in_play_html(p, today) for p in live[5:]))
    with right, card("play-results"):
        show('<p class="sd-card-title">Latest results</p>')
        show("".join(result_html(r) for r in picks.iloc[::-1].head(5).to_dict("records")) or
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
