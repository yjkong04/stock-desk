"""Price-only ML features and labels for the v1 forecasting model.

Scope, per `docs/PROJECT_STATUS.md`'s "Scoped: Phase 3 quantitative modeling" entry:

- Features are the same point-in-time-clean price signals `desk/signals.py` already computes
  (momentum, volatility, z-score, drawdown, RSI, relative return vs SPY) -- this module does not
  redefine them, it reuses `signals.compute()`.
- Fundamentals are deliberately excluded: `desk/fetch/edgar.py` fetches live with no persisted
  as-of/filing date, so using it to label historical rows would be look-ahead leakage
  (`CLAUDE.md` SS4/SS5).
- The forward-return label for a given day is only ever computed from prices that occur *after*
  that day, and the features for that same day only ever look at prices up to and including it --
  the point-in-time boundary a backtest must respect.

`feature_label_rows` is a pure function over two already-fetched closing-price series (testable
without a database, like `signals.py`). `build_dataset` is the only piece that touches SQLite.
"""
from __future__ import annotations

from collections.abc import Sequence

from desk import config, signals

RELATIVE_RETURN_DAYS = 21  # the look-back of relative_return_21d_vs_benchmark
MIN_HISTORY_DAYS = 20  # signals.compute()'s own minimum; rows below this simply can't score.


def forward_return(closes: Sequence[float], index: int, horizon: int) -> float | None:
    """Return over the next `horizon` trading days starting *after* `closes[index]`.
    None if there isn't enough future data yet or the starting price is zero."""
    target = index + horizon
    if index < 0 or target >= len(closes) or not closes[index]:
        return None
    return closes[target] / closes[index] - 1


def feature_label_rows(
    ticker: str,
    ticker_prices: Sequence[dict],
    benchmark_prices: Sequence[dict],
    horizon: int,
) -> list[dict]:
    """Build one row per eligible trading day for `ticker`.

    `ticker_prices`/`benchmark_prices`: oldest-to-newest lists of {"date": iso_str, "close": float}
    (the shape `desk.db.recent_closes` returns). Matched by date, not by position, since the two
    series aren't guaranteed to share every trading day.

    Each row's features use only `ticker_prices[: t + 1]` (today and earlier); its label uses
    `ticker_prices[t + horizon]` (strictly later) minus the benchmark's return over the same
    window, i.e. excess return vs SPY -- never using data a model wouldn't have had on day `t`.

    A day is skipped (not included) when there isn't enough trailing history for `signals.compute`
    to return a result, or not enough future history for the label, or the benchmark is missing a
    needed date -- never filled with a placeholder value.
    """
    closes = [p["close"] for p in ticker_prices]
    dates = [p["date"] for p in ticker_prices]
    bench_close_by_date = {p["date"]: p["close"] for p in benchmark_prices}

    rows: list[dict] = []
    for t in range(len(closes)):
        ticker_fwd = forward_return(closes, t, horizon)
        if ticker_fwd is None:
            continue

        bench_start = bench_close_by_date.get(dates[t])
        bench_end = bench_close_by_date.get(dates[t + horizon])
        if bench_start is None or bench_end is None or not bench_start:
            continue

        # signals.compute pairs the two series by position, so the benchmark window has to cover exactly the
        # ticker's own last 22 dates. With a date missing, leave the relative return out instead of shifting it.
        bench_window = [bench_close_by_date.get(d) for d in dates[max(0, t - RELATIVE_RETURN_DAYS): t + 1]]
        aligned = [c for c in bench_window if c is not None]
        features = signals.compute(closes[: t + 1], aligned if len(aligned) == len(bench_window) else None)
        if features is None:
            continue

        rows.append({
            "ticker": ticker,
            "date": dates[t],
            "label_end_date": dates[t + horizon],  # the label isn't known before this day's close
            **features,
            "label_excess_return": ticker_fwd - (bench_end / bench_start - 1),
        })
    return rows


def build_dataset(conn, tickers: Sequence[str], horizon: int, benchmark: str = config.BENCHMARK) -> list[dict]:
    """Pooled cross-sectional training rows for every ticker in `tickers` (excluding `benchmark`
    itself), across all its available history. One model is trained on the combined result rather
    than one model per ticker -- with ~139 trading days per ticker, pooling is what makes the
    sample size usable at all (see PROJECT_STATUS.md)."""
    from desk import db  # local import: keeps this module importable/testable without sqlite3

    last_benchmark_date = db.last_price_date(conn, benchmark)
    if last_benchmark_date is None:
        return []
    benchmark_prices = db.recent_closes(conn, benchmark, last_benchmark_date, n=10_000)

    rows: list[dict] = []
    for ticker in tickers:
        if ticker == benchmark:
            continue
        last_date = db.last_price_date(conn, ticker)
        if last_date is None:
            continue
        ticker_prices = db.recent_closes(conn, ticker, last_date, n=10_000)
        rows.extend(feature_label_rows(ticker, ticker_prices, benchmark_prices, horizon))
    return rows
