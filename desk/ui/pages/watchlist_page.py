"""Watchlist: add/remove tickers, sparkline rows, and a detail view per ticker."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from desk import clock, config, db, snapshot
from desk.fetch.edgar import Edgar, EdgarError
from desk.ui import charts
from desk.ui.components import (card, esc, esc_block, fmt_big_money, fmt_money, fmt_pct, label_with_help,
                                link, show)

LABELS = {
    "revenue": "Revenue",
    "net_income": "Net income",
    "operating_cash_flow": "Cash from operations",
    "cash": "Cash",
    "long_term_debt": "Long-term debt",
    "total_assets": "Total assets",
    "total_liabilities": "Total liabilities",
}


def fundamentals_rows(fundamentals: dict) -> list[tuple[str, str, str, str]]:
    rows = []
    for key, label in LABELS.items():
        f = fundamentals.get(key)
        if not isinstance(f, dict):
            continue
        value, form, period = f.get("value"), f.get("form"), f.get("period_end")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not form or not period:
            continue
        rows.append((key, label, fmt_big_money(value), f"{form}, period ending {period}"))
    return rows


def thirty_day_change(closes: list[dict]) -> float | None:
    if len(closes) < 2 or not closes[0]["close"]:
        return None
    return closes[-1]["close"] / closes[0]["close"] - 1


@st.cache_resource(ttl=86400, show_spinner=False)
def _edgar_client() -> Edgar | None:
    try:
        return Edgar(config.SEC_USER_AGENT)
    except EdgarError:
        return None


def _search_results(client: Edgar | None, query: str) -> list[dict]:
    if client is None:
        return []
    try:
        return client.search(query, limit=8)
    except Exception:
        return []


def _search_panel(conn) -> None:
    query = st.text_input("Search by company name or ticker", placeholder="e.g. Apple or AAPL",
                          key="watch-search")
    if not query.strip():
        return
    client = _edgar_client()
    if client is None:
        show('<p class="sd-muted">Ticker search needs SEC_USER_AGENT set in .env.</p>')
        return
    matches = _search_results(client, query)
    if not matches:
        show('<p class="sd-muted">No US-listed companies matched that search.</p>')
        return
    for m in matches:
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.markdown(f'<p class="sd-body"><span class="sd-num">{esc(m["ticker"])}</span> '
                    f'<span class="sd-muted">{esc(m["name"])}</span></p>', unsafe_allow_html=True)
        if c2.button("Add to watchlist", key=f"add-{m['ticker']}"):
            try:
                db.add_ticker(conn, m["ticker"], clock.utcnow())
                st.rerun()
            except ValueError as e:
                show(f'<p class="sd-muted">{esc(e)}</p>')


def _add_form(conn) -> None:
    with card("watch-add"):
        with st.form("add-ticker", clear_on_submit=True, border=False):
            c1, c2 = st.columns([4, 1])
            ticker = c1.text_input("Add a ticker", placeholder="e.g. MSFT", label_visibility="collapsed")
            if c2.form_submit_button("Add", type="primary") and ticker.strip():
                try:
                    db.add_ticker(conn, ticker, clock.utcnow())
                    st.rerun()
                except ValueError as e:
                    show(f'<p class="sd-muted">{esc(e)}</p>')
        show(f'<p class="sd-muted">Up to {config.MAX_WATCHLIST} tickers. New tickers are analyzed from the next nightly run.</p>')
        _search_panel(conn)


def _detail(conn, ticker: str, today) -> None:
    with card(f"detail-{ticker}"):
        show(f'<p class="sd-card-title">{esc(ticker)}</p>')
        closes = db.recent_closes(conn, ticker, today, 200)
        if closes:
            st.altair_chart(charts.price_chart(pd.DataFrame(closes)), use_container_width=True)
        try:
            latest = snapshot.latest(config.RAW_DIR, f"ticker_{ticker}")
        except (json.JSONDecodeError, OSError, ValueError):
            latest = None
            show('<p class="sd-muted">Couldn\'t read the latest filings data.</p>')
        payload = latest[1] if latest else None
        data = (payload.get("data") if isinstance(payload, dict) else None) or {}
        if not isinstance(data, dict):
            data = {}
        fundamentals = data.get("fundamentals") or {}
        rows = fundamentals_rows(fundamentals if isinstance(fundamentals, dict) else {})
        if rows:
            show('<p class="sd-label">Fundamentals (from SEC filings)</p>')
            show("".join(f'<p class="sd-body"><span class="sd-num">{esc(v)}</span> {label_with_help(label, key)} '
                         f'<span class="sd-muted">· {esc(asof)}</span></p>' for key, label, v, asof in rows))
        insider = data.get("insider_filings") or []
        insider = [f for f in insider if isinstance(f, dict) and isinstance(f.get("url"), str)
                   and isinstance(f.get("filed"), str)] if isinstance(insider, list) else []
        if insider:
            show('<p class="sd-label">Insider filings (Form 4)</p><ul class="sd-list">' +
                 "".join(f"<li>{link(f['url'], 'Form 4 filed ' + f['filed'])}</li>" for f in insider) + "</ul>")
        history = conn.execute("SELECT as_of_date, summary_json FROM summaries WHERE ticker=? "
                               "ORDER BY as_of_date DESC, id DESC LIMIT 10", (ticker,)).fetchall()
        if history:
            show('<p class="sd-label">What the AI said</p>')
            for h in history:
                try:
                    text = json.loads(h["summary_json"])["summary"]
                except (ValueError, KeyError, TypeError):
                    continue
                show(f'<p class="sd-body"><span class="sd-muted">{esc(h["as_of_date"])} · </span>'
                     f'{esc_block(text)}</p>')


def render(conn, now: datetime) -> None:
    today = now.astimezone(ZoneInfo(config.MARKET_TZ)).date()
    _add_form(conn)
    tickers = db.active_watchlist(conn)
    if not tickers:
        with card("watch-empty"):
            show('<p class="sd-muted">The watchlist is empty. Add a few tickers you want the AI to follow.</p>')
        return
    for t in tickers:
        closes = db.recent_closes(conn, t, today, 30)
        change = thirty_day_change(closes)
        with card(f"watch-{t}"):
            c1, c2, c3, c4 = st.columns([2, 2, 2, 1], vertical_alignment="center")
            last = fmt_money(closes[-1]["close"]) if closes else "No prices yet"
            c1.markdown(f'<p class="sd-card-title">{esc(t)}</p><p class="sd-muted">{esc(last)}</p>',
                        unsafe_allow_html=True)
            if len(closes) >= 2:
                c2.altair_chart(charts.sparkline(pd.DataFrame(closes), up=(change or 0) >= 0), width="content")
            if change is not None:
                c3.markdown(f'<p class="sd-num sd-{"gain" if change >= 0 else "loss"}">{fmt_pct(change)} '
                            f'<span class="sd-muted">30 sessions</span></p>', unsafe_allow_html=True)
            if c4.button("Remove", key=f"remove-{t}"):
                db.remove_ticker(conn, t)
                st.rerun()
    choice = st.selectbox("Details for", tickers, key="watch-detail")
    _detail(conn, choice, today)
