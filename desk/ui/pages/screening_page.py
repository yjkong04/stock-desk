"""Stock Discovery / Screening: filter the cached candidate universe (CLAUDE.md section 3A)
by fundamental and quantitative criteria, without ever fetching anything live.

All data comes from `db.universe_metrics_wide`, populated by the separate `universe_refresh.py`
batch pipeline (see docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md).
This page does no financial calculation of its own -- only reads, filters, and displays what the
pipeline already computed, and reuses `db.add_ticker` for the watchlist action.
"""
from __future__ import annotations

import math
from datetime import date, datetime

import pandas as pd
import streamlit as st

from desk import clock, db, market_calendar
from desk.ui.components import MINUS, card, esc, fmt_big_money, show
from desk.ui.glossary import GLOSSARY

# Each tuple is (metric_key, label, kind). `kind` controls only how the slider and table display
# the value -- "pct" multiplies by 100 for display, "money" divides by 1e9 (billions) for
# display, "ratio" is shown as-is. The underlying filter always compares against the raw,
# unscaled value stored by the pipeline.
SLIDER_METRICS: list[tuple[str, str, str]] = [
    ("market_cap", "Market cap ($B)", "money"),
    ("revenue_yoy_growth", "Revenue growth (YoY)", "pct"),
    ("net_margin", "Net margin", "pct"),
    ("momentum_21d", "Momentum (21d)", "pct"),
    ("momentum_63d", "Momentum (63d)", "pct"),
    ("volatility_21d_annualized", "Volatility (21d, annualized)", "pct"),
    ("price_to_sales", "Price / Sales", "ratio"),
    ("drawdown_from_recent_high", "Drawdown from recent high", "pct"),
    ("relative_return_21d_vs_benchmark", "Return vs. S&P 500 (21d)", "pct"),
    ("liabilities_to_assets", "Liabilities / Assets", "pct"),
    ("cash_to_debt", "Cash / Debt", "ratio"),
]


# --- pure helpers (no Streamlit, unit-testable directly) ------------------
def default_ranges(rows: list[dict], metric_keys: list[str]) -> dict[str, tuple[float, float]]:
    """The observed (min, max) for each metric, computed only from tickers that actually have
    that metric -- never padded with a fabricated default. A metric absent from every row in
    `rows` is simply absent from the returned dict, so callers know not to render a slider for it."""
    ranges: dict[str, tuple[float, float]] = {}
    for key in metric_keys:
        values = [r[key] for r in rows if key in r]
        if values:
            ranges[key] = (min(values), max(values))
    return ranges


def filter_rows(rows: list[dict], selected: dict[str, tuple[float, float]],
                 full_ranges: dict[str, tuple[float, float]]) -> list[dict]:
    """Keep rows whose metrics fall inside every *narrowed* filter in `selected`.

    A filter left at its full observed range never excludes anyone -- including tickers missing
    that metric entirely. A filter that has been narrowed excludes a ticker missing that metric
    too, since a missing value can't be shown to satisfy a range check (CLAUDE.md section 4:
    never silently fill a missing value).

    "At its full range" is checked with `math.isclose`, not `==`: `selected`'s bounds come from
    a UI slider that round-trips display units through `scale_to_display`/`scale_from_display`
    (e.g. multiply by 100, then divide by 100 for a "pct" metric), and that round trip is not
    always bit-exact in floating point (0.2221 * 100 / 100 != 0.2221 on a real machine). An exact
    `==` check would occasionally treat an untouched slider as "narrowed" and silently drop
    tickers missing that metric for no reason the user asked for -- exactly the bug this
    function exists to prevent."""
    out = []
    for row in rows:
        keep = True
        for key, (lo, hi) in selected.items():
            full = full_ranges.get(key)
            if full is None or (math.isclose(lo, full[0]) and math.isclose(hi, full[1])):
                continue  # untouched filter (or no observed range at all) -- never excludes
            if key not in row or not (lo <= row[key] <= hi):
                keep = False
                break
        if keep:
            out.append(row)
    return out


def scale_to_display(kind: str, value: float) -> float:
    if kind == "money":
        return value / 1e9
    if kind == "pct":
        return value * 100
    return value


def scale_from_display(kind: str, value: float) -> float:
    if kind == "money":
        return value * 1e9
    if kind == "pct":
        return value / 100
    return value


def format_value(kind: str, value) -> str:
    # `value not in (value,)` looks like a classic NaN check (NaN != NaN) but is wrong in
    # practice: CPython's tuple-membership test short-circuits on identity (`x is x`) before
    # falling back to `==`, so `nan in (nan,)` is True and this would never catch a NaN. Use
    # math.isnan/isinf explicitly instead -- both are currently unreachable through the live
    # upsert_universe_metrics write path (its `value REAL NOT NULL` schema rejects NaN, though
    # not inf), but this function's whole job is correct missing-data display, so it should not
    # rely on an upstream constraint it doesn't control to stay correct.
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return MINUS
    if kind == "money":
        return fmt_big_money(value)
    if kind == "pct":
        return f"{value * 100:.2f}%"
    return f"{value:.2f}"


def _run_summary(run) -> str:
    if run is None:
        return "never run"
    when = run["finished_at"] or run["started_at"]
    tail = "" if run["finished_at"] else " (still running)"
    return f"{when}{tail}"


def price_signals_stale(conn, now: datetime) -> date | None:
    """Return the last completed NYSE session when cached price signals are older than it;
    None when there are no price signals yet or they cover that session. Screening refuses to
    rank on a stale price slate instead of silently sorting 3-week-old prices; a fundamentals-
    only cache (no quantitative_risk rows) is not treated as stale."""
    as_of = db.latest_universe_price_as_of(conn)
    if as_of is None:
        return None
    latest_session = market_calendar.last_completed_session(now)
    return latest_session if as_of < latest_session else None


# --- Streamlit rendering ---------------------------------------------------
def render(conn, now: datetime) -> None:
    show('<p class="sd-body">Filter the cached candidate universe by fundamentals and recent '
         'price behavior. Every slider defaults to the full range actually observed in the '
         'cached data -- an untouched slider never excludes a ticker. This only reads data the '
         'nightly/weekly universe refresh jobs already cached; nothing here triggers a live '
         'fetch.</p>')

    price_run = db.latest_universe_run(conn, "price")
    fundamentals_run = db.latest_universe_run(conn, "fundamentals")
    with st.container():
        show(f'<p class="sd-muted">Price signals last refreshed: {esc(_run_summary(price_run))} '
             f'&middot; Fundamentals last refreshed: {esc(_run_summary(fundamentals_run))}</p>')

    rows = db.universe_metrics_wide(conn)
    if not rows:
        with card("screen-empty"):
            show('<p class="sd-muted">No candidate universe cached yet -- run universe_refresh.py '
                 '(see docs) to populate it before screening.</p>')
        return

    stale_through = price_signals_stale(conn, now)
    if stale_through is not None:
        with card("screen-stale-prices"):
            show(f'<p class="sd-muted">Cached price signals are older than the latest NYSE session '
                 f'({esc(stale_through.isoformat())}). Re-run '
                 f'<code>universe_refresh.py --kind price</code> before screening; ranking on a stale '
                 f'slate is refused rather than shown as current.</p>')
        return

    metric_keys = [key for key, _, _ in SLIDER_METRICS]
    full_ranges = default_ranges(rows, metric_keys)

    rail, main = st.columns([1, 2.36], gap="large")
    selected: dict[str, tuple[float, float]] = {}
    with rail, card("screen-filters"):
        show('<p class="sd-card-title">Filters</p>')
        for key, label, kind in SLIDER_METRICS:
            full = full_ranges.get(key)
            if full is None:
                continue  # no candidate has this metric cached yet -- nothing to filter on
            lo, hi = full
            if lo == hi:
                continue  # every candidate has the same single value -- a slider can't narrow it
            disp_lo, disp_hi = scale_to_display(kind, lo), scale_to_display(kind, hi)
            step = (disp_hi - disp_lo) / 100 or 0.01
            chosen = st.slider(label, min_value=disp_lo, max_value=disp_hi,
                                value=(disp_lo, disp_hi), step=step, key=f"screen-{key}",
                                help=GLOSSARY.get(key), persist_state="session")
            selected[key] = (scale_from_display(kind, chosen[0]), scale_from_display(kind, chosen[1]))

    matches = filter_rows(rows, selected, full_ranges)

    with main:
        show(f'<p class="sd-title">{len(matches)} of {len(rows)} candidates match</p>')
        if not matches:
            show('<p class="sd-muted">No cached candidates satisfy these filters.</p>')
            return

        table_rows = []
        for r in sorted(matches, key=lambda r: r["ticker"]):
            table_row = {"Ticker": r["ticker"], "Name": r.get("name", MINUS)}
            for key, label, kind in SLIDER_METRICS:
                table_row[label] = format_value(kind, r.get(key)) if key in r else MINUS
            table_rows.append(table_row)
        st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch")

        for r in sorted(matches, key=lambda r: r["ticker"]):
            with st.container(key=f"row-off-{r['ticker']}"):
                name, add = st.columns([3, 1], vertical_alignment="center")
                with name:
                    show(f'<p class="sd-row-name"><b>{esc(r["ticker"])}</b><small>{esc(r.get("name", ""))}</small></p>')
                clicked = add.button("Add to watchlist", key=f"screen-add-{r['ticker']}", width="stretch")
            if clicked:
                try:
                    db.add_ticker(conn, r["ticker"], clock.utcnow())
                    show(f'<p class="sd-muted">Added {esc(r["ticker"])} to the watchlist.</p>')
                except ValueError as e:
                    show(f'<p class="sd-muted">{esc(e)}</p>')
