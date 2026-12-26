"""Model Performance: transparent walk-forward evaluation of the v1 price-only forecasting
models -- plain linear regression and Ridge -- against the historical-average baseline
(CLAUDE.md section 3C / section 5).

This page never shows a live prediction -- only backtested evaluation metrics. There is no
Predictions page yet because, as of this evaluation, neither model has demonstrated an advantage
over the baseline (see docs/modeling_methodology.md); shipping a model-generated forecast
without that evidence would violate CLAUDE.md section 10 ("never present predictions as facts").
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from desk import config, db
from desk.features import price_features
from desk.models import training
from desk.ui.components import MINUS, card, fmt_pct, label_with_help, show
from desk.ui.glossary import GLOSSARY

N_FOLDS = 5  # see docs/modeling_methodology.md for why 5 is the current ceiling on this data
HORIZON_KEY = "1w"  # the only horizon with enough history to walk-forward over -- see PROJECT_STATUS.md


@st.cache_data(ttl=3600, show_spinner=False)
def _build_rows(tickers: tuple[str, ...], horizon: int, db_path: str) -> list[dict]:
    conn = db.connect(db_path)
    try:
        return price_features.build_dataset(conn, list(tickers), horizon)
    finally:
        conn.close()


def _metrics_row(label: str, pooled: dict) -> dict:
    return {
        "Model": label,
        "Scored": pooled["n_scored_total"],
        "MAE": f"{pooled['mae']:.4f}" if pooled["mae"] is not None else MINUS,
        "RMSE": f"{pooled['rmse']:.4f}" if pooled["rmse"] is not None else MINUS,
        "Directional accuracy": fmt_pct(pooled["directional_accuracy"], change=False) if pooled["directional_accuracy"] is not None else MINUS,
        "Rank correlation": f"{pooled['mean_rank_correlation']:.3f}" if pooled["mean_rank_correlation"] is not None else MINUS,
    }


def render(conn, now: datetime) -> None:
    show('<p class="sd-body">How well does a model trained only on price history predict a ticker\'s '
         'next-1-week return relative to SPY, compared with simply guessing the historical average? '
         'Evaluated with walk-forward splits (train on an earlier stretch, test on the stretch right after '
         'it, slide forward, repeat) so nothing is scored on dates the model could have learned from.</p>')

    tickers = [t for t in db.active_watchlist(conn) if t != config.BENCHMARK]
    if not tickers:
        with card("model-perf-empty"):
            show('<p class="sd-muted">No watchlist tickers yet -- add some on the Watchlist page first.</p>')
        return

    horizon = config.HORIZONS[HORIZON_KEY]
    rows = _build_rows(tuple(sorted(tickers)), horizon, str(config.DB_PATH))

    with card("model-perf-coverage"):
        dates = sorted({r["date"] for r in rows})
        show(f'<p class="sd-body">{label_with_help("Coverage", "coverage")}: <b>{len(rows)}</b> pooled rows across '
             f'<b>{len(tickers)}</b> tickers, <b>{len(dates)}</b> distinct trading days'
             + (f" ({dates[0]} → {dates[-1]})" if dates else "") + ".</p>")

    if len(rows) == 0:
        with card("model-perf-no-data"):
            show('<p class="sd-muted">Not enough price history yet to build a single evaluation row. Check '
                 'back once the nightly job has accumulated more daily closes.</p>')
        return

    comparison = training.compare_to_baseline(rows, n_folds=N_FOLDS)
    baseline_result = comparison["baseline"]["result"]
    n_folds_run = baseline_result["n_folds_run"]

    with card("model-perf-folds"):
        show(f'<p class="sd-body">{label_with_help("Walk-forward folds", "walk_forward")}: '
             f'<b>{n_folds_run}</b> of <b>{N_FOLDS}</b> '
             f'{label_with_help("requested rounds completed", "n_folds")}.</p>')
        if n_folds_run < N_FOLDS:
            show('<p class="sd-muted">Fewer folds ran than requested -- there isn\'t enough distinct trading-day '
                 'history yet to walk forward further. Treat these results as a thin, low-confidence sample.</p>')

    if comparison["baseline"]["pooled"]["n_scored_total"] == 0:
        with card("model-perf-unscored"):
            show('<p class="sd-muted">No test rows were scored in any fold -- there isn\'t enough data to '
                 'evaluate anything yet. Not showing any metrics rather than a misleading empty table.</p>')
        return

    table = pd.DataFrame([
        _metrics_row("Historical average (baseline)", comparison["baseline"]["pooled"]),
        _metrics_row("Linear regression (price features)", comparison["linear"]["pooled"]),
        _metrics_row("Ridge regression (price features)", comparison["ridge"]["pooled"]),
    ])
    with card("model-perf-table"):
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            "MAE": st.column_config.Column(help=GLOSSARY["mae"]),
            "RMSE": st.column_config.Column(help=GLOSSARY["rmse"]),
            "Directional accuracy": st.column_config.Column(help=GLOSSARY["directional_accuracy"]),
            "Rank correlation": st.column_config.Column(help=GLOSSARY["mean_rank_correlation"]),
        })

        for model_name, verdict_key in (("Linear regression", "linear_beats_baseline"),
                                         ("Ridge regression", "ridge_beats_baseline")):
            verdict = comparison[verdict_key]
            if verdict is None:
                show(f'<p class="sd-muted">Not enough scored predictions to compare {model_name} to the '
                     'baseline yet.</p>')
            elif verdict:
                show(f'<p class="sd-body"><b>{model_name} currently beats the baseline</b> on both MAE and RMSE '
                     'across these folds. Still not shown as a live forecast -- see the caveats below before '
                     'trusting it.</p>')
            else:
                show(f'<p class="sd-body"><b>{model_name} has not beaten the historical-average baseline</b> on '
                     'this data. Per CLAUDE.md\'s modeling rules, a model is only kept once it clears this bar -- '
                     'so this page exists to show the evaluation honestly, not to sell a model that isn\'t '
                     'earning its place yet.</p>')

    with card("model-perf-caveats"):
        show('<p class="sd-muted">Both models are evaluated on the same pooled, cross-sectional rows (price '
             'features only -- no fundamentals, since there is no point-in-time-safe fundamentals history yet; '
             'see docs/decisions and PROJECT_STATUS.md). Directional accuracy near 50% means both models are '
             'close to a coin flip at this horizon with this much history. These numbers will change, likely a '
             'lot, as more nightly price history accumulates.</p>')
