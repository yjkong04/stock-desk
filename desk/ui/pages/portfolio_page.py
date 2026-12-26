"""Paper portfolio: value vs SPY, positions, trade log, starting capital."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import db, metrics, portfolio, splits
from desk.ui import charts
from desk.ui.components import card, esc, fact_row, fmt_money, fmt_pct, fmt_signed_money, market_head, show, tone


def _settings(conn) -> None:
    has_fills = conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0] > 0
    with st.expander("Settings"):
        amount = st.number_input("Starting capital", min_value=min(1000.0, portfolio.starting_capital(conn)), step=1000.0,
                                 value=portfolio.starting_capital(conn), disabled=has_fills)
        if has_fills:
            show('<p class="sd-muted">Starting capital is locked after the first trade.</p>')
        else:
            show('<p class="sd-muted">Changing it resets the chart, since no trades have happened yet.</p>')
        if not has_fills and st.button("Save starting capital"):
            portfolio.set_starting_capital(conn, amount)
            st.rerun()


def _splits_since_trading(conn) -> list[tuple[str, str]]:
    """Splits that make an earlier trade's share count differ from today's."""
    first = conn.execute("SELECT ticker, MIN(filled_on) AS d FROM fills GROUP BY ticker ORDER BY ticker").fetchall()
    return [(ex, f"{r['ticker']} split {splits.describe(ratio)}") for r in first
            for ex, ratio in db.splits_for(conn, r["ticker"]).items() if ex > r["d"]]


def _positions_html(conn, as_of, last) -> str:
    pos, cost = portfolio.positions(conn, as_of), portfolio.cost_basis(conn, as_of)
    rows = []
    for t, sh in sorted(pos.items()):
        px = db.latest_close_on_or_before(conn, t, as_of)
        average = cost.get(t, 0.0) / sh
        held = f"{sh:,.4f}".rstrip("0").rstrip(".") + f" shares at {fmt_money(average)} on average"
        if px is None:  # no stored close: say so instead of valuing the position at zero
            rows.append(fact_row(t, "No price yet", held))
            continue
        gain = px / average - 1 if average else None
        rows.append(fact_row(t, fmt_money(sh * px), f"{held}, last close {fmt_money(px)}",
                             f"{sh * px / last['portfolio_value']:.1%} of portfolio"
                             + ("" if gain is None else f", {fmt_pct(gain)} since bought")))
    rows.append(fact_row("Cash", fmt_money(last["cash"]),
                         value_sub=f"{last['cash'] / last['portfolio_value']:.1%} of portfolio"))
    return "".join(rows)


def render(conn, now: datetime) -> None:
    start = portfolio.starting_capital(conn)
    eq = pd.read_sql_query("SELECT * FROM equity ORDER BY date", conn)
    if eq.empty:
        with card("portfolio-empty"):
            show(f'<p class="sd-title">Portfolio</p><p class="sd-body">The paper portfolio starts with '
                 f'{fmt_money(start, cents=False)} in cash. Its value shows up here after the first nightly run.</p>')
        _settings(conn)
        return

    last = eq.iloc[-1]
    ret = last["portfolio_value"] / start - 1
    spy_ret = last["spy_value"] / start - 1
    main, side = st.columns([2.36, 1], gap="large")
    with main:
        show(market_head("PF", "Paper portfolio", fmt_money(last["portfolio_value"], cents=False)))
        show(f'<div class="sd-legend"><span><span class="sd-key sd-key-stock"></span>Your paper portfolio '
             f'<b>{fmt_pct(ret)}</b></span><span><span class="sd-key sd-key-spy"></span>SPY <b>{fmt_pct(spy_ret)}</b>'
             '</span><span>since the start</span></div>')
        chosen = st.session_state.get("range-equity") or "3M"
        st.altair_chart(charts.equity_chart(charts.filter_range(eq, chosen)), width="stretch")
        with st.container(horizontal_alignment="right"):
            st.segmented_control("Range", list(charts.RANGES), default="3M", key="range-equity",
                                 label_visibility="collapsed", persist_state="session")
    with side, card("pf-summary"):
        show('<p class="sd-card-title">Against the market</p>'
             + fact_row("Since the start", fmt_signed_money(last["portfolio_value"] - start), value_sub=fmt_pct(ret),
                        tone=tone(ret))
             + fact_row("Compared with SPY", fmt_pct(ret - spy_ret), f"SPY: {fmt_pct(spy_ret)} over the same time",
                        tone=tone(ret - spy_ret))
             + fact_row("Worst drop from a peak", fmt_pct(metrics.max_drawdown(eq["portfolio_value"].tolist()), change=False),
                        "Also called max drawdown"))

    as_of = pd.Timestamp(last["date"]).date()
    with card("pf-positions"):
        show('<p class="sd-card-title">Positions</p>' + _positions_html(conn, as_of, last))

    fills = pd.read_sql_query("SELECT f.filled_on AS Date, f.side AS Side, f.ticker AS Ticker, f.shares AS Shares, "
                              "f.price AS Price FROM fills f ORDER BY f.id DESC", conn)
    if not fills.empty:
        with card("pf-trades"):
            show('<p class="sd-card-title">Trade log</p>')
            fills["Side"] = fills["Side"].str.capitalize()
            fills["Price"] = fills["Price"].map(fmt_money)
            st.dataframe(fills, hide_index=True, width="stretch")
            for ex_date, text in _splits_since_trading(conn):
                show(f'<p class="sd-muted">{esc(text)} on {ex_date}. Trades before that date are listed as they '
                     'happened, in old shares; Positions counts today’s shares.</p>')
    _settings(conn)
