"""Paper portfolio: value vs SPY, positions, trade log, starting capital."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import db, metrics, portfolio, splits
from desk.ui import charts
from desk.ui.components import card, esc, fmt_money, fmt_pct, fmt_signed_money, show, stat, tone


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


def render(conn, now: datetime) -> None:
    start = portfolio.starting_capital(conn)
    eq = pd.read_sql_query("SELECT * FROM equity ORDER BY date", conn)
    if eq.empty:
        with card("portfolio-empty"):
            show(f'<p class="sd-body">The paper portfolio starts with {fmt_money(start, cents=False)} in cash. '
                 'Its value shows up here after the first nightly run.</p>')
        _settings(conn)
        return

    last = eq.iloc[-1]
    ret = last["portfolio_value"] / start - 1
    spy_ret = last["spy_value"] / start - 1
    c1, c2, c3 = st.columns(3)
    with c1, card("pf-value"):
        show(stat("Paper portfolio", fmt_money(last["portfolio_value"], cents=False),
                  f"{fmt_signed_money(last['portfolio_value'] - start)} · {fmt_pct(ret)} since start", tone(ret)))
    with c2, card("pf-vs-spy"):
        show(stat("Compared with SPY", fmt_pct(ret - spy_ret), f"SPY: {fmt_pct(spy_ret)} over the same time",
                  tone(ret - spy_ret)))
    with c3, card("pf-drawdown"):
        show(stat("Worst drop from a peak", fmt_pct(metrics.max_drawdown(eq["portfolio_value"].tolist())),
                  "Also called max drawdown"))

    with card("pf-chart"):
        rng = st.segmented_control("Range", list(charts.RANGES), default="3M", key="equity-range",
                                   label_visibility="collapsed", persist_state="session") or "3M"
        st.altair_chart(charts.equity_chart(charts.filter_range(eq, rng)), use_container_width=True)

    as_of = pd.Timestamp(last["date"]).date()
    pos = portfolio.positions(conn, as_of)
    cost = portfolio.cost_basis(conn, as_of)
    with card("pf-positions"):
        show('<p class="sd-card-title">Positions</p>')
        if not pos:
            show(f'<p class="sd-muted">All cash: {fmt_money(last["cash"])}.</p>')
        else:
            rows = []
            for t, sh in sorted(pos.items()):
                px = db.latest_close_on_or_before(conn, t, as_of) or 0.0
                rows.append({"Ticker": t, "Shares": round(sh, 4), "Average cost": fmt_money(cost.get(t, 0.0) / sh), "Last close": fmt_money(px),
                             "Value": fmt_money(sh * px), "Share of portfolio": f"{sh * px / last['portfolio_value']:.1%}"})
            rows.append({"Ticker": "Cash", "Shares": None, "Average cost": None, "Last close": None, "Value": fmt_money(last["cash"]),
                         "Share of portfolio": f"{last['cash'] / last['portfolio_value']:.1%}"})
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

    fills = pd.read_sql_query("SELECT f.filled_on AS Date, f.side AS Side, f.ticker AS Ticker, f.shares AS Shares, "
                              "f.price AS Price FROM fills f ORDER BY f.id DESC", conn)
    if not fills.empty:
        with card("pf-trades"):
            show('<p class="sd-card-title">Trade log</p>')
            fills["Side"] = fills["Side"].str.capitalize()
            fills["Price"] = fills["Price"].map(fmt_money)
            st.dataframe(fills, hide_index=True, use_container_width=True)
            for ex_date, text in _splits_since_trading(conn):
                show(f'<p class="sd-muted">{esc(text)} on {ex_date}. Trades before that date are listed as they '
                     'happened, in old shares; Positions counts today’s shares.</p>')
    _settings(conn)
