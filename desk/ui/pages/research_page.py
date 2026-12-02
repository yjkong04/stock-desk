"""Research: a single-ticker deep-dive page -- company overview, historical performance,
SEC fundamentals, derived valuation ratios, and the user's own qualitative notes.

Every number shown here is either a direct passthrough of a `desk/` calculation or plain
historical observation (never a prediction -- see CLAUDE.md section 10).
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import clock, config, db, metrics, signals, valuation
from desk.fetch import company, prices
from desk.fetch.edgar import is_quarterly_period, quarterly_only
from desk.ui import charts
from desk.ui.components import card, esc, fmt_big_money, fmt_money, fmt_pct, show
from desk.ui.pages.watchlist_page import LABELS, _edgar_client, fundamentals_rows

MAX_DESCRIPTION_CHARS = 300


@st.cache_data(ttl=3600, show_spinner=False)
def _overview(ticker: str) -> dict:
    return company.overview(ticker)


@st.cache_data(ttl=1800, show_spinner=False)
def _price_history(ticker: str) -> list[dict]:
    return prices.price_history(ticker)


def truncate_description(text: str | None, limit: int = MAX_DESCRIPTION_CHARS) -> str:
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def last_moving_average(values: list[float], n: int) -> float | None:
    """The most recent non-None value from metrics.moving_average, or None when there
    isn't enough history (fewer than n trading days) for that window."""
    ma = metrics.moving_average(values, n)
    for v in reversed(ma):
        if v is not None:
            return v
    return None


def apply_ttm(periods: list[dict]) -> list[dict]:
    """Trailing-twelve-month view of a quarterly fundamentals series: each point becomes the sum
    of itself and the preceding 3 quarters, cancelling out seasonal patterns (e.g. a holiday-
    quarter revenue spike) that the raw quarterly series shows but a smoothed trend shouldn't.
    Drops the first 3 points, which don't have a full trailing window yet -- never shows a
    partial-window sum as if it were a real TTM figure."""
    values = [p["value"] for p in periods]
    ttm = metrics.trailing_sum(values, n=4)
    return [{**p, "value": v} for p, v in zip(periods, ttm) if v is not None]


def closes_for_return(rows: list[dict]) -> tuple[list[float], bool]:
    """Closes to use for a total-return calculation, preferring dividend-adjusted prices.
    Uses `adj_close` for every row only when ALL rows have it (never mixes adjusted and
    unadjusted prices within one return calculation, which would distort the result around
    dividend dates); otherwise falls back to plain `close` for the whole series. Returns
    (closes, used_adjusted) so callers can disclose when dividends are excluded."""
    if rows and all(r.get("adj_close") is not None for r in rows):
        return [r["adj_close"] for r in rows], True
    return [r["close"] for r in rows], False


def relative_return_vs_benchmark(ticker_rows: list[dict],
                                 benchmark_rows: list[dict]) -> tuple[float | None, bool]:
    """Ticker's total_return minus the benchmark's total_return over the same date range,
    aligning the benchmark to the ticker's dates (ticker_rows defines the window). Returns
    (relative_return, used_adjusted) -- used_adjusted is True only when both series' returns
    were computed from dividend-adjusted closes."""
    if len(ticker_rows) < 2 or not benchmark_rows:
        return None, False
    ticker_closes, ticker_adj = closes_for_return(ticker_rows)
    ticker_total = metrics.total_return(ticker_closes)
    if ticker_total is None:
        return None, False
    dates = {r["date"] for r in ticker_rows}
    bench_window = [r for r in benchmark_rows if r["date"] in dates]
    if len(bench_window) < 2:
        return None, False
    bench_closes, bench_adj = closes_for_return(bench_window)
    bench_total = metrics.total_return(bench_closes)
    if bench_total is None:
        return None, False
    return ticker_total - bench_total, ticker_adj and bench_adj


def _resolve_ticker(conn) -> str | None:
    watchlist = db.active_watchlist(conn)
    default = watchlist[0] if watchlist else ""
    raw = st.text_input("Ticker", value=default, key="research-ticker",
                        placeholder="e.g. AAPL")
    client = _edgar_client()
    query = raw.strip()
    if client is not None and query and len(query) >= 2:
        try:
            matches = client.search(query, limit=5)
        except Exception:
            matches = []
        exact = {m["ticker"] for m in matches}
        if matches and raw.strip().upper() not in exact | {""}:
            show('<p class="sd-muted">Did you mean: ' +
                 ", ".join(f'<span class="sd-num">{esc(m["ticker"])}</span> ({esc(m["name"])})'
                           for m in matches) + "?</p>")
    if not raw.strip():
        show('<p class="sd-muted">Enter a ticker to research.</p>')
        return None
    try:
        return db.normalize_ticker(raw)
    except ValueError as e:
        show(f'<p class="sd-muted">{esc(e)}</p>')
        return None


def _overview_section(ticker: str) -> dict:
    with card(f"research-overview-{ticker}"):
        show('<p class="sd-card-title">Company overview</p>')
        show('<p class="sd-muted">Live estimate from Yahoo Finance -- coverage and accuracy vary by ticker; '
             "treat this as a convenience snapshot, not an authoritative record.</p>")
        overview = _overview(ticker)
        name = overview.get("name") or "Not available"
        show(f'<p class="sd-body"><span class="sd-num">{esc(ticker)}</span> &middot; {esc(name)}</p>')
        c1, c2, c3, c4 = st.columns(4)
        for col, label, key, fmt in (
            (c1, "Sector", "sector", str), (c2, "Industry", "industry", str),
            (c3, "Exchange", "exchange", str), (c4, "Market cap", "market_cap", fmt_big_money),
        ):
            value = overview.get(key)
            text = "Not available" if value is None else fmt(value)
            cls = "sd-muted" if value is None else "sd-body"
            col.markdown(f'<p class="sd-label">{esc(label)}</p><p class="{cls}">{esc(text)}</p>',
                        unsafe_allow_html=True)
        description = truncate_description(overview.get("description"))
        show(f'<p class="sd-body">{esc(description)}</p>' if description
             else '<p class="sd-muted">No business description available.</p>')
    return overview


def _performance_section(ticker: str) -> list[dict]:
    with card(f"research-performance-{ticker}"):
        show('<p class="sd-card-title">Historical performance</p>')
        show('<p class="sd-muted">Observed from past prices -- not a forecast of future returns.</p>')
        rows = _price_history(ticker)
        if not rows:
            show(f'<p class="sd-muted">No price data available for {esc(ticker)}.</p>')
            return []
        closes = [r["close"] for r in rows]
        ret_closes, used_adj = closes_for_return(rows)
        bench_rows = _price_history(config.BENCHMARK) if ticker != config.BENCHMARK else rows
        total = metrics.total_return(ret_closes)
        drawdown = metrics.max_drawdown(closes)
        vol = signals.volatility(closes, 21)
        rel, rel_adj = (relative_return_vs_benchmark(rows, bench_rows) if ticker != config.BENCHMARK
                        else (None, False))

        total_suffix = "" if used_adj else ", excludes dividends"
        rel_suffix = "" if rel_adj else " (price only)"
        row1 = st.columns(2)
        total_cls = "" if total is None else ("sd-gain" if total >= 0 else "sd-loss")
        row1[0].markdown(f'<p class="sd-label">Total return ({len(rows)} sessions{total_suffix})</p>'
                         f'<p class="sd-body {total_cls}">'
                         f'{fmt_pct(total) if total is not None else "Not available"}</p>',
                         unsafe_allow_html=True)
        row1[1].markdown(f'<p class="sd-label">Max drawdown</p>'
                         f'<p class="sd-body sd-loss">{fmt_pct(drawdown)}</p>', unsafe_allow_html=True)

        row2 = st.columns(2)
        row2[0].markdown(f'<p class="sd-label">21-day annualized volatility</p>'
                         f'<p class="sd-body">{fmt_pct(vol) if vol is not None else "Not enough history"}</p>',
                         unsafe_allow_html=True)
        rel_text = fmt_pct(rel) if rel is not None else "Not available"
        rel_cls = "" if rel is None else ("sd-gain" if rel >= 0 else "sd-loss")
        row2[1].markdown(f'<p class="sd-label">Relative return vs {esc(config.BENCHMARK)}{rel_suffix}</p>'
                         f'<p class="sd-body {rel_cls}">{esc(rel_text)}</p>',
                         unsafe_allow_html=True)

        st.altair_chart(charts.price_chart(pd.DataFrame(rows)), use_container_width=True)

        ma50, ma200 = last_moving_average(closes, 50), last_moving_average(closes, 200)
        last_close = closes[-1]
        for n, ma in ((50, ma50), (200, ma200)):
            if ma is None:
                show(f'<p class="sd-muted">{n}D MA: not enough history yet.</p>')
            else:
                side = "above" if last_close >= ma else "below"
                show(f'<p class="sd-body">{n}D MA: {esc(fmt_money(ma))} '
                     f'<span class="sd-muted">-- price is {side} it</span></p>')
    return rows


@st.cache_data(ttl=3600, show_spinner=False)
def _fundamentals_history(ticker: str) -> dict:
    """Every reported value per metric (oldest to newest) -- fetched once per ticker and reused
    for both the latest-snapshot rows and the trend chart below, rather than hitting SEC twice."""
    client = _edgar_client()
    if client is None:
        return {}
    try:
        return client.history(ticker)
    except Exception:
        return {}


def _fundamentals_section(ticker: str) -> tuple[dict, dict]:
    """Returns (fundamentals_latest_snapshot, single_cadence_history) -- the latest snapshot uses
    whatever was most recently reported (same as before trend charts existed), but the trend
    chart and the valuation section's growth rates use quarterly_only()'s single-cadence series,
    never mixing quarterly and full-fiscal-year figures in one comparison."""
    with card(f"research-fundamentals-{ticker}"):
        show('<p class="sd-card-title">Fundamentals &middot; Reported (SEC filings)</p>')
        history = _fundamentals_history(ticker)
        if not history:
            show('<p class="sd-muted">Fundamentals unavailable.</p>')
            return {}, {}
        fundamentals = {key: periods[-1] for key, periods in history.items()}
        rows = fundamentals_rows(fundamentals)
        single_cadence = quarterly_only(history)
        if not rows:
            show('<p class="sd-muted">No reported fundamentals found for this ticker.</p>')
            return fundamentals, single_cadence
        show("".join(f'<p class="sd-body"><span class="sd-num">{esc(v)}</span> {esc(label)} '
                     f'<span class="sd-muted">&middot; {esc(asof)}</span></p>' for label, v, asof in rows))

        trendable = {key: periods for key, periods in single_cadence.items() if len(periods) >= 2}
        show('<p class="sd-label">Trend</p>')
        if not trendable:
            show('<p class="sd-muted">Not enough historical data points yet for a trend chart.</p>')
        else:
            options = {LABELS.get(key, key): key for key in trendable}
            choice = st.selectbox("Metric", list(options.keys()), key=f"trend-metric-{ticker}",
                                  label_visibility="collapsed")
            periods = trendable[options[choice]]
            is_quarterly = all(is_quarterly_period(p) for p in periods)
            ttm_eligible = is_quarterly and len(periods) >= 4
            use_ttm = False
            if ttm_eligible:
                use_ttm = st.checkbox("Trailing twelve months (smooths seasonal quarters)",
                                      key=f"ttm-{ticker}-{options[choice]}")
            if use_ttm:
                periods = apply_ttm(periods)
            st.altair_chart(charts.fundamentals_trend_chart(pd.DataFrame(periods)), use_container_width=True)
    return fundamentals, single_cadence


_PERCENT_RATIOS = {"net_margin", "operating_cash_flow_margin", "liabilities_to_assets",
                   "revenue_yoy_growth", "net_income_yoy_growth"}
_CATEGORY_TITLES = {"growth": "Growth", "valuation": "Valuation", "profitability": "Profitability",
                    "financial_health": "Financial health"}


def format_ratio_value(key: str, value: float) -> str:
    return fmt_pct(value) if key in _PERCENT_RATIOS else f"{value:.2f}x"


def _valuation_section(ticker: str, fundamentals: dict, history: dict, market_cap: float | None) -> None:
    with card(f"research-valuation-{ticker}"):
        show('<p class="sd-card-title">Valuation &amp; financial health</p>')
        show('<p class="sd-muted">Calculated from reported fundamentals above -- '
             "not an opinion on whether the stock is cheap or expensive.</p>")
        ratios = {**valuation.compute_growth_rates(history), **valuation.compute_ratios(fundamentals, market_cap)}
        if not ratios:
            show('<p class="sd-muted">No valuation, growth, or financial-health ratios could be '
                 "computed from the available fundamentals.</p>")
        else:
            by_category: dict[str, list[tuple[str, dict]]] = {}
            for key, info in ratios.items():
                by_category.setdefault(info["category"], []).append((key, info))
            for category in ("growth", "valuation", "profitability", "financial_health"):
                items = by_category.get(category)
                if not items:
                    continue
                show(f'<p class="sd-label">{esc(_CATEGORY_TITLES[category])}</p>')
                show("".join(
                    f'<p class="sd-body"><span class="sd-num">{esc(format_ratio_value(k, i["value"]))}</span> '
                    f'{esc(i["label"])} <span class="sd-muted">&middot; as of {esc(i["as_of"])}</span></p>'
                    for k, i in items))
        with st.expander("Why aren't P/E, P/B, etc. shown?"):
            for label, reason in valuation.missing_ratio_reasons().items():
                show(f'<p class="sd-body"><span class="sd-num">{esc(label.replace("_", " "))}</span>: '
                     f'<span class="sd-muted">{esc(reason)}</span></p>')


def _notes_section(conn, ticker: str, now: datetime) -> None:
    with card(f"research-notes-{ticker}"):
        show('<p class="sd-card-title">Research notes</p>')
        show('<p class="sd-muted">Your own thesis and observations -- not computed or sourced data.</p>')
        existing = db.get_research_notes(conn, ticker)
        text = st.text_area("Notes", value=existing, key=f"notes-{ticker}", height=180,
                            label_visibility="collapsed")
        if st.button("Save notes", key=f"save-notes-{ticker}"):
            db.save_research_notes(conn, ticker, text, clock.utcnow())
            st.rerun()


def render(conn, now: datetime) -> None:
    ticker = _resolve_ticker(conn)
    if ticker is None:
        return

    top = st.columns(2)
    with top[0]:
        overview = _overview_section(ticker)
    with top[1]:
        _performance_section(ticker)

    bottom = st.columns(2)
    with bottom[0]:
        fundamentals, history = _fundamentals_section(ticker)
    with bottom[1]:
        _valuation_section(ticker, fundamentals, history, overview.get("market_cap"))

    _notes_section(conn, ticker, now)
