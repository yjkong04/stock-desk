"""Research: a single-ticker deep-dive page -- company overview, historical performance,
SEC fundamentals, derived valuation ratios, and the user's own qualitative notes.

Every number shown here is either a direct passthrough of a `desk/` calculation or plain
historical observation (never a prediction -- see CLAUDE.md section 10).
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import streamlit as st

from desk import clock, config, db, metrics, scoring, signals, valuation
from desk.fetch import company, prices
from desk.fetch.edgar import is_quarterly_period, quarterly_only, trailing_year
from desk.ui import charts
from desk.ui.components import (MINUS, card, esc, esc_block, fmt_big_money, fmt_money, fmt_pct, label_with_help, market_head,
                                show)
from desk.ui.pages.watchlist_page import LABELS, _edgar_client, fundamentals_rows

MAX_DESCRIPTION_CHARS = 300
TREND_LABELS = LABELS | {
    "stockholders_equity": "Stockholders' equity", "capital_expenditures": "Capital expenditures",
}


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


def extract_metrics(fundamentals: dict, year: dict, history: dict, market_cap: float | None,
                    closes: list[float], benchmark_closes: list[float] | None) -> dict[str, float]:
    """Flatten the growth/ratio/signal outputs for one ticker into the plain
    `{metric_key: value}` shape desk/scoring.py::compute_score expects.

    `valuation.compute_growth_rates`/`compute_ratios` return richer
    `{metric_key: {"value": ..., "label": ..., ...}}` dicts -- only the bare
    numeric value is kept here. `signals.compute` already returns a flat
    dict (or None when there are fewer than 20 closes), so it's merged in
    as-is. `year` is edgar.trailing_year() of the unfiltered history."""
    merged: dict[str, float] = {}
    growth = valuation.compute_growth_rates(history)
    merged.update({k: v["value"] for k, v in growth.items()})
    ratios = valuation.compute_ratios(fundamentals, year, market_cap)
    merged.update({k: v["value"] for k, v in ratios.items()})
    signal_values = signals.compute(closes, benchmark_closes)
    if signal_values is not None:
        merged.update(signal_values)
    return merged


def _peer_metrics(conn, focus_ticker: str, focus_sector: str | None, today: date) -> dict[str, dict[str, float]]:
    """Same-sector watchlist tickers' flat metric dicts, reusing this page's own
    cached fetch functions (decision 0005: watchlist-as-peer-group, no new fetch
    machinery, no extra rate-limit exposure beyond viewing the page already causes)."""
    if not focus_sector:
        return {}
    peers: dict[str, dict[str, float]] = {}
    for peer in db.active_watchlist(conn):
        if peer == focus_ticker:
            continue
        peer_overview = _overview(peer)
        if peer_overview.get("sector") != focus_sector:
            continue
        peer_history = valuation.recent(_fundamentals_history(peer), today)
        peer_fundamentals = {key: periods[-1] for key, periods in peer_history.items()}
        peer_rows = _price_history(peer)
        if not peer_rows:
            continue
        peer_closes = [r["close"] for r in peer_rows]
        bench_rows = _price_history(config.BENCHMARK) if peer != config.BENCHMARK else peer_rows
        bench_closes = [r["close"] for r in bench_rows]
        # quarterly_only(), not the raw history -- growth rates must never compare a quarter
        # against a mixed-in full-fiscal-year total (same bug class fixed for the Valuation
        # section's growth rates; see edgar.quarterly_only's docstring).
        peer_result = extract_metrics(peer_fundamentals, trailing_year(peer_history),
                                      valuation.recent(quarterly_only(peer_history), today),
                                      peer_overview.get("market_cap"), peer_closes, bench_closes)
        if peer_result:
            peers[peer] = peer_result
    return peers


_SCORE_CATEGORY_ORDER = ("growth", "profitability", "financial_health", "valuation", "quantitative_risk")


def _score_section(conn, ticker: str, overview: dict, fundamentals: dict, year: dict, history: dict,
                   closes: list[float], benchmark_closes: list[float] | None, today: date) -> None:
    with card(f"research-score-{ticker}"):
        show('<p class="sd-card-title">Investment score</p>')
        company_metrics = extract_metrics(fundamentals, year, history, overview.get("market_cap"),
                                          closes, benchmark_closes or [])
        peer_metrics = _peer_metrics(conn, ticker, overview.get("sector"), today)
        result = scoring.compute_score(company_metrics, peer_metrics)
        composite = result["composite"]
        total = len(result["categories"])
        scored = sum(info["score"] is not None for info in result["categories"].values())
        if scored == 0:
            show('<p class="sd-muted">Not enough data to compute a score yet -- too few '
                 "fundamentals, price history, or peer comparisons are available for this ticker.</p>")
            return

        if composite is None:
            show(f'<p class="sd-muted">Not enough data for an overall score: only {scored} of {total} categories '
                 f"can be scored, and it takes at least {scoring.MIN_CATEGORIES}. What can be scored is below. "
                 "It covers only part of the picture, and is NOT a buy/sell recommendation.</p>")
        else:
            basis = "Out of 100" if scored == total else f"Out of 100, from {scored} of {total} categories"
            show(f'<div class="sd-payout"><span>{basis}</span><b class="sd-total">{composite:.1f}</b></div>')
            show('<p class="sd-muted">This is NOT a buy/sell recommendation -- it is a quantitative '
                 "snapshot across growth, profitability, financial health, valuation, and risk, each "
                 "scored against same-sector watchlist peers where enough are tracked. A strong "
                 "composite can still hide a real weakness in one category below -- read the "
                 "breakdown, don't just take the headline number.</p>")

        for category in _SCORE_CATEGORY_ORDER:
            info = result["categories"].get(category)
            if info is None:
                continue
            show(_category_html(info, category))
            if not info["metrics"]:
                show('<p class="sd-muted">No computable metrics for this category.</p>')
                continue
            with st.expander(f"How {info['label'].lower()} was scored"):
                show("".join(_score_metric_html(key, metric) for key, metric in info["metrics"].items()))


def _category_html(info: dict, category: str) -> str:
    """A score category as a row: a bar as long as its score out of 100, and the score in a pill."""
    score = info["score"]
    bar = "" if score is None else f'<div class="sd-bar" style="width:{min(max(score, 0), 100):.0f}%"></div>'
    if score is None:
        note = "Not enough data"
    else:  # no weight means there is no overall score for this category to be part of
        note = f'weight {info["weight"] * 100:.0f}%' if info["weight"] else ""
    return (f'<div class="sd-option"><span>{label_with_help(info["label"], category)}{bar}</span>'
            f'<small>{esc(note)}</small><span class="sd-chance">{MINUS if score is None else f"{score:.1f}"}</span></div>')


def _score_metric_html(key: str, metric: dict) -> str:
    if metric["sector_adjusted"]:
        source = f'Sector-adjusted ({metric["peer_count"]} peers)'
    else:
        source = f'Generic benchmark ({metric["peer_count"]} peers, not enough tracked in this sector)'
    label = label_with_help(LABELS.get(key) or key.replace("_", " "), key)
    return (f'<div class="sd-row"><span>{label}<small>{esc(source)}</small></span><span class="sd-end">'
            f'<b>{esc(format_score_metric_value(key, metric["value"]))}</b><small>score {metric["score"]:.1f}</small>'
            '</span></div>')


def _resolve_ticker(conn) -> str | None:
    watchlist = db.active_watchlist(conn)
    default = watchlist[0] if watchlist else ""
    raw = st.text_input("Ticker", value=default, key="research-ticker",
                        placeholder="e.g. AAPL", persist_state="session")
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

        st.altair_chart(charts.price_chart(pd.DataFrame(rows)), width="stretch")
        total_suffix = "" if used_adj else ", excludes dividends"
        rel_suffix = "" if rel_adj else " (price only)"
        row1 = st.columns(2)
        total_cls = "" if total is None else ("sd-gain" if total >= 0 else "sd-loss")
        row1[0].markdown(f'<p class="sd-label">{label_with_help(f"Total return ({len(rows)} sessions{total_suffix})", "total_return")}</p>'
                         f'<p class="sd-body {total_cls}">'
                         f'{fmt_pct(total) if total is not None else "Not available"}</p>',
                         unsafe_allow_html=True)
        row1[1].markdown(f'<p class="sd-label">{label_with_help("Max drawdown", "max_drawdown")}</p>'
                         f'<p class="sd-body sd-loss">{fmt_pct(drawdown, change=False)}</p>', unsafe_allow_html=True)

        row2 = st.columns(2)
        row2[0].markdown(f'<p class="sd-label">{label_with_help("21-day annualized volatility", "volatility")}</p>'
                         f'<p class="sd-body">{fmt_pct(vol, change=False) if vol is not None else "Not enough history"}</p>',
                         unsafe_allow_html=True)
        rel_text = fmt_pct(rel) if rel is not None else "Not available"
        rel_cls = "" if rel is None else ("sd-gain" if rel >= 0 else "sd-loss")
        rel_label = label_with_help(f"Relative return vs {config.BENCHMARK}{rel_suffix}", "relative_return")
        row2[1].markdown(f'<p class="sd-label">{rel_label}</p>'
                         f'<p class="sd-body {rel_cls}">{esc(rel_text)}</p>',
                         unsafe_allow_html=True)

        ma50, ma200 = last_moving_average(closes, 50), last_moving_average(closes, 200)
        last_close = closes[-1]
        for n, ma in ((50, ma50), (200, ma200)):
            ma_label = label_with_help(f"{n}D MA", "moving_average")
            if ma is None:
                show(f'<p class="sd-muted">{ma_label}: not enough history yet.</p>')
            else:
                side = "above" if last_close >= ma else "below"
                show(f'<p class="sd-body">{ma_label}: {esc(fmt_money(ma))} '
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


def _fundamentals_section(ticker: str) -> None:
    """What was reported, however old, each with its date. The latest snapshot uses whatever was most recently
    reported, but the trend chart uses quarterly_only()'s single-cadence series, never mixing quarterly and
    full-fiscal-year figures in one comparison."""
    with card(f"research-fundamentals-{ticker}"):
        show('<p class="sd-card-title">Fundamentals &middot; Reported (SEC filings)</p>')
        history = _fundamentals_history(ticker)
        if not history:
            show('<p class="sd-muted">Fundamentals unavailable.</p>')
            return
        fundamentals = {key: periods[-1] for key, periods in history.items()}
        rows = fundamentals_rows(fundamentals)
        single_cadence = quarterly_only(history)
        if not rows:
            show('<p class="sd-muted">No reported fundamentals found for this ticker.</p>')
            return
        show("".join(f'<div class="sd-row"><span>{label_with_help(label, key)}<small>{esc(asof)}</small></span>'
                     f'<b class="sd-end">{esc(v)}</b></div>' for key, label, v, asof in rows))

        trendable = {key: periods for key, periods in single_cadence.items() if len(periods) >= 2}
        show('<p class="sd-label">Trend</p>')
        if not trendable:
            show('<p class="sd-muted">Not enough historical data points yet for a trend chart.</p>')
        else:
            options = {TREND_LABELS.get(key, key.replace("_", " ").capitalize()): key for key in trendable}
            choice = st.selectbox("Metric", list(options.keys()), key=f"trend-metric-{ticker}",
                                  label_visibility="collapsed", persist_state="session")
            periods = trendable[options[choice]]
            is_quarterly = all(is_quarterly_period(p) for p in periods)
            ttm_eligible = is_quarterly and len(periods) >= 4
            use_ttm = False
            if ttm_eligible:
                use_ttm = st.checkbox("Trailing twelve months (smooths seasonal quarters)",
                                      key=f"ttm-{ticker}-{options[choice]}", persist_state="session")
            if use_ttm:
                periods = apply_ttm(periods)
            st.altair_chart(charts.fundamentals_trend_chart(pd.DataFrame(periods)), width="stretch")


_PERCENT_RATIOS = {"net_margin", "operating_cash_flow_margin", "liabilities_to_assets",
                   "revenue_yoy_growth", "net_income_yoy_growth"}
_CATEGORY_TITLES = {"growth": "Growth", "valuation": "Valuation", "profitability": "Profitability",
                    "financial_health": "Financial health"}


# Percentages that say how big something is, not how much it changed, so they get no plus sign.
_LEVELS = {"net_margin", "operating_cash_flow_margin", "liabilities_to_assets", "volatility_21d_annualized",
           "drawdown_from_recent_high"}


def format_ratio_value(key: str, value: float) -> str:
    return fmt_pct(value, change=key not in _LEVELS) if key in _PERCENT_RATIOS else f"{value:.2f}x"


# Score-section metrics not covered by `_PERCENT_RATIOS`/`format_ratio_value` above
# (those two were defined for the Valuation & financial health section's narrower
# metric set). These are all genuine multiples ("x"); everything else `desk/scoring.py`
# scores is a percentage-like figure.
_SCORE_RATIO_MULTIPLES = {"price_to_sales", "cash_to_debt", "price_to_earnings",
                          "price_to_book", "price_to_free_cash_flow"}


def format_score_metric_value(key: str, value: float) -> str:
    return f"{value:.2f}x" if key in _SCORE_RATIO_MULTIPLES else fmt_pct(value, change=key not in _LEVELS)


def _valuation_section(ticker: str, fundamentals: dict, year: dict, history: dict, market_cap: float | None,
                       outdated: dict[str, str]) -> None:
    """`outdated` holds the metrics too old to calculate with, and the date of each one's newest filing."""
    with card(f"research-valuation-{ticker}"):
        show('<p class="sd-card-title">Valuation &amp; financial health</p>')
        show('<p class="sd-muted">Calculated from reported fundamentals above -- '
             "not an opinion on whether the stock is cheap or expensive. Price multiples and the cash flow "
             "margin use the last 12 months.</p>")
        if outdated:
            names = ", ".join(f"{TREND_LABELS[key]} ({end})" for key, end in outdated.items())
            show(f'<p class="sd-muted">Left out of these ratios and the score, because the newest filed figure is more '
                 f"than {valuation.MAX_FACT_AGE_DAYS} days old: {esc(names)}.</p>")
        if fundamentals and not {"revenue", "net_income"} <= year.keys() | outdated.keys():
            show('<p class="sd-muted">The filings don\'t cover a full year of revenue and profit, so some ratios '
                 "are left out.</p>")
        ratios = {**valuation.compute_growth_rates(history), **valuation.compute_ratios(fundamentals, year, market_cap)}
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
                show(f'<p class="sd-label">{label_with_help(_CATEGORY_TITLES[category], category)}</p>')
                show("".join(
                    f'<div class="sd-row"><span>{label_with_help(i["label"], k)}<small>As of {esc(i["as_of"])}</small></span>'
                    f'<b class="sd-end">{esc(format_ratio_value(k, i["value"]))}</b></div>'
                    for k, i in items))
        with st.expander("Which ratios are missing, and why?"):
            for label, reason in valuation.missing_ratio_reasons().items():
                show(f'<p class="sd-body"><span class="sd-num">{esc(label.replace("_", " "))}</span>: '
                     f'<span class="sd-muted">{esc(reason)}</span></p>')


def _save_notes(conn, ticker: str, replacing: str) -> None:
    """Button callback. If another window saved first, nothing is written and the page shows both versions."""
    text = st.session_state[f"notes-{ticker}"]
    if db.save_research_notes(conn, ticker, text, clock.utcnow(), replacing=replacing):
        st.session_state[f"notes-base-{ticker}"] = text


def _use_saved_notes(ticker: str, saved: str) -> None:
    st.session_state[f"notes-{ticker}"] = st.session_state[f"notes-base-{ticker}"] = saved


def _notes_section(conn, ticker: str) -> None:
    """The box holds a draft. `base` is the saved text the draft started from, so that comparing it with what is
    saved now shows whether another window has changed the notes since."""
    box, base_key = f"notes-{ticker}", f"notes-base-{ticker}"
    with card(f"research-notes-{ticker}"):
        show('<p class="sd-card-title">Research notes</p>')
        show('<p class="sd-muted">Your own thesis and observations -- not computed or sourced data.</p>')
        saved = db.get_research_notes(conn, ticker)
        draft = st.session_state.get(box)
        if draft == saved:
            st.session_state[base_key] = saved
        elif draft is None or draft == st.session_state.get(base_key):
            # No unsaved typing, so show the latest. Setting the box only when it differs matters: setting it
            # resends its text to the browser, which would erase anything being typed at that moment.
            _use_saved_notes(ticker, saved)
        base = st.session_state.setdefault(base_key, saved)
        text = st.text_area("Notes", key=box, height=180, label_visibility="collapsed", persist_state="session")
        if saved != base:
            show('<p class="sd-body"><b>These notes were changed in another window.</b> Yours above are not saved. '
                 f'The saved version is:</p><p class="sd-muted">{esc_block(saved) or "(empty)"}</p>')
            mine, theirs = st.columns(2)
            mine.button("Replace with mine", key=f"notes-mine-{ticker}", width="stretch", on_click=_save_notes,
                        args=(conn, ticker, saved))
            theirs.button("Use the saved version", key=f"notes-theirs-{ticker}", width="stretch",
                          on_click=_use_saved_notes, args=(ticker, saved))
            return
        st.button("Save notes", key=f"save-notes-{ticker}", on_click=_save_notes, args=(conn, ticker, base))
        if text != saved:
            show('<p class="sd-body"><b>Not saved yet.</b> Press Save notes to keep your changes.</p>')
        else:
            # Typing reaches the app only on leaving the box, so theme.py hides this line while the box has focus.
            show(f'<p class="sd-muted sd-saved">{"Saved." if saved else "No notes yet."}</p>')


def render(conn, now: datetime) -> None:
    ticker = _resolve_ticker(conn)
    if ticker is None:
        return

    # Fetch (all cached) what the score section needs up front so it can render first,
    # as the headline "so what" answer -- the sections below repeat these same cached
    # calls to build their own views, which costs nothing extra since they're cached.
    score_overview = _overview(ticker)
    all_history = _fundamentals_history(ticker)
    # Old filings are still shown under Fundamentals, but never set against today's price.
    score_raw_history = valuation.recent(all_history, now.date())
    outdated = {key: periods[-1]["period_end"] for key, periods in all_history.items() if key not in score_raw_history}
    score_fundamentals = {key: periods[-1] for key, periods in score_raw_history.items()}
    # quarterly_only(), not the raw history -- compute_growth_rates must never compare a
    # quarter against a mixed-in full-fiscal-year total. `score_fundamentals` above still
    # keeps every cadence, like _fundamentals_section's latest snapshot -- only the growth-rate
    # input needs a single, consistent one.
    score_history = valuation.recent(quarterly_only(score_raw_history), now.date())
    score_rows = _price_history(ticker)
    score_closes = [r["close"] for r in score_rows]
    score_bench_rows = (_price_history(config.BENCHMARK) if ticker != config.BENCHMARK else score_rows)
    score_bench_closes = [r["close"] for r in score_bench_rows]

    show(market_head(ticker, score_overview.get("sector") or "Sector not available",
                     score_overview.get("name") or ticker))
    main, side = st.columns([1.7, 1], gap="large")
    with main:
        _performance_section(ticker)
        overview = _overview_section(ticker)
    with side:
        _score_section(conn, ticker, score_overview, score_fundamentals, trailing_year(score_raw_history),
                       score_history, score_closes, score_bench_closes, now.date())

    bottom = st.columns(2)
    with bottom[0]:
        _fundamentals_section(ticker)
    with bottom[1]:
        _valuation_section(ticker, score_fundamentals, trailing_year(score_raw_history), score_history,
                           overview.get("market_cap"), outdated)

    _notes_section(conn, ticker)
