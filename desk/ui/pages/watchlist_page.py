"""Watchlist: add/remove tickers, sparkline rows, and a detail view per ticker."""
from __future__ import annotations

import json
from datetime import datetime
from typing import TypeGuard
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from desk import clock, config, db, snapshot
from desk.fetch import form4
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


def _is_number(x) -> TypeGuard[int | float]:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _fmt_shares(x: float) -> str:
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def _trade_text(t: dict, who: str) -> str:
    category, meaning = t.get("category"), t.get("code_meaning")
    if category == form4.OPEN_MARKET_BUY:
        what = "bought"
    elif category == form4.OPEN_MARKET_SELL:
        what = "sold"
    else:
        what = f"{meaning or 'other transaction'}: {t.get('direction') or 'moved'}"
    shares, price, value, held = (t.get(k) for k in ("shares", "price", "value", "shares_held_after"))
    text = f"{t.get('date') or 'Date not given'} · {who} · {what} "
    text += _fmt_shares(shares) if _is_number(shares) else "an unstated number"
    text += f" of {t.get('security') or 'shares'}"
    text += f" at {fmt_money(price)}" if _is_number(price) else ", price not given"
    if _is_number(value):
        text += f" ({fmt_money(value, cents=False)} total)"
    if _is_number(held):
        kind = f" {t['ownership']}ly" if t.get("ownership") in ("direct", "indirect") else ""
        text += f" · {_fmt_shares(held)} held{kind} after"
    return text


def insider_sections(filings) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """Groups parsed Form 4 transactions into (heading, [(text, url, link text)]) sections, leaving out empty
    ones. Snapshots saved before amounts were parsed, and unreadable filings, keep just their date and link."""
    market, routine, plain = [], [], []
    for f in filings if isinstance(filings, list) else []:
        if not (isinstance(f, dict) and isinstance(f.get("url"), str) and isinstance(f.get("filed"), str)):
            continue
        source = (f["url"], "Form 4 filed " + f["filed"])
        trades, insiders = f.get("transactions"), f.get("insiders")
        trades = [t for t in trades if isinstance(t, dict)] if isinstance(trades, list) else []
        if not trades:
            plain.append(("No transactions reported" if f.get("amounts_parsed") is True else "", *source))
            continue
        who = "; ".join(f"{i.get('name')} ({i['role']})" if i.get("role") else str(i.get("name"))
                        for i in (insiders if isinstance(insiders, list) else []) if isinstance(i, dict))
        for t in trades:
            is_market = t.get("category") in (form4.OPEN_MARKET_BUY, form4.OPEN_MARKET_SELL)
            (market if is_market else routine).append((_trade_text(t, who or "Name not given"), *source))
    sections = [("Insider buys and sells (open market or private)", market),
                ("Insider grants, option exercises, tax withholding and other", routine),
                ("Insider filings without amounts (Form 4)", plain)]
    return [(heading, rows) for heading, rows in sections if rows]


_WIDTHS = [1.1, 1.2, 1.3, 1.5, 1.1]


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
                          key="watch-search", persist_state="session")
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
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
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
        show('<p class="sd-card-title">Follow a stock</p>')
        with st.form("add-ticker", clear_on_submit=True, border=False):
            c1, c2 = st.columns([2, 1])
            ticker = c1.text_input("Add a ticker", placeholder="e.g. MSFT", label_visibility="collapsed")
            if c2.form_submit_button("Add", type="primary", width="stretch") and ticker.strip():
                try:
                    db.add_ticker(conn, ticker, clock.utcnow())
                    st.rerun()
                except ValueError as e:
                    show(f'<p class="sd-muted">{esc(e)}</p>')
        show(f'<p class="sd-muted">Up to {config.MAX_WATCHLIST} tickers. New tickers are analyzed from the next nightly run.</p>')
        _search_panel(conn)


def _detail(conn, ticker: str, today) -> None:
    with card(f"detail-{ticker}"):
        show(f'<p class="sd-title">{esc(ticker)}</p>')
        closes = db.recent_closes(conn, ticker, today, 200)
        if closes:
            st.altair_chart(charts.price_chart(pd.DataFrame(closes)), width="stretch")
        try:
            latest = snapshot.latest(config.RAW_DIR, f"ticker_{ticker}")
            unreadable = False
        except (json.JSONDecodeError, OSError, ValueError):
            latest, unreadable = None, True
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
        insiders = insider_sections(data.get("insider_filings"))
        for heading, filings in insiders:
            show(f'<p class="sd-label">{esc(heading)}</p><ul class="sd-list">' +
                 "".join(f"<li>{esc_block(text) + ' · ' if text else ''}{link(url, label)}</li>"
                         for text, url, label in filings) + "</ul>")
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
        if not (closes or rows or insiders or history or unreadable):
            show(f'<p class="sd-muted">No prices, filings or AI notes for {esc(ticker)} yet. '
                 "New tickers are analyzed from the next nightly run.</p>")


def _rows(conn, tickers: list[str], today) -> None:
    with st.container(key="row-head"):
        head = st.columns(_WIDTHS)
        for column, text in zip(head, (f"Following ({len(tickers)})", "Last close", "Last 30 sessions")):
            with column:
                show(f'<p class="sd-cols">{text}</p>')
    for t in tickers:
        closes = db.recent_closes(conn, t, today, 30)
        change = thirty_day_change(closes)
        with st.container(key=f"row-off-{t}"):
            name, last, move, line, remove = st.columns(_WIDTHS, vertical_alignment="center")
            with name:
                show(f'<p class="sd-row-name"><b>{esc(t)}</b></p>')
            with last:
                show(f'<p class="sd-row-name">{esc(fmt_money(closes[-1]["close"]) if closes else "No prices yet")}</p>')
            if change is not None:
                with move:
                    show(f'<p class="sd-big sd-{"gain" if change >= 0 else "loss"}">{fmt_pct(change)}</p>')
            if len(closes) >= 2:
                line.altair_chart(charts.sparkline(pd.DataFrame(closes), up=(change or 0) >= 0), width="content")
            if remove.button("Remove", key=f"remove-{t}", width="stretch"):
                db.remove_ticker(conn, t)
                st.rerun()


def render(conn, now: datetime) -> None:
    today = now.astimezone(ZoneInfo(config.MARKET_TZ)).date()
    tickers = db.active_watchlist(conn)
    main, side = st.columns([2.36, 1], gap="large")
    with side:
        _add_form(conn)
    with main:
        if not tickers:
            show('<p class="sd-body">The watchlist is empty. Add a few tickers you want the AI to follow.</p>')
            return
        _rows(conn, tickers, today)
    choice = st.selectbox("Details for", tickers, key="watch-detail", persist_state="session")
    _detail(conn, choice, today)
