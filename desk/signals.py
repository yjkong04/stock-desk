"""Quantitative price signals, computed locally (no LLM, no network).

These are plain statistics over closing prices: momentum, volatility, how far
the price sits from its own recent distribution (z-score), drawdown from a
recent high, RSI, and return relative to the benchmark. They get attached to
each ticker's data bundle so the analyst sees numbers alongside news/filings,
and `anomaly_flags` turns the more extreme readings into plain-English alerts
that show up in that ticker's summary (and from there, the digest).

Kept as pure functions over `Sequence[float]` (like desk/metrics.py) so they're
testable without a database; `compute_for_ticker` is the only piece that touches
SQLite.
"""
from __future__ import annotations

import statistics
from collections.abc import Sequence
from datetime import date

TRADING_DAYS_PER_YEAR = 252


def momentum(closes: Sequence[float], n: int) -> float | None:
    if len(closes) <= n or not closes[-1 - n]:
        return None
    return closes[-1] / closes[-1 - n] - 1


def volatility(closes: Sequence[float], n: int = 21) -> float | None:
    if len(closes) < n + 1:
        return None
    window = closes[-(n + 1):]
    rets = [window[i] / window[i - 1] - 1 for i in range(1, len(window)) if window[i - 1]]
    if len(rets) < 2:
        return None
    return statistics.pstdev(rets) * TRADING_DAYS_PER_YEAR ** 0.5


def zscore(closes: Sequence[float]) -> float | None:
    if len(closes) < 20:
        return None
    sd = statistics.pstdev(closes)
    if not sd:
        return None
    return (closes[-1] - statistics.fmean(closes)) / sd


def drawdown_from_high(closes: Sequence[float]) -> float | None:
    if not closes:
        return None
    peak = max(closes)
    return closes[-1] / peak - 1 if peak else None


def rsi(closes: Sequence[float], n: int = 14) -> float | None:
    if len(closes) < n + 1:
        return None
    window = closes[-(n + 1):]
    gains = [window[i] - window[i - 1] for i in range(1, len(window)) if window[i] >= window[i - 1]]
    losses = [window[i - 1] - window[i] for i in range(1, len(window)) if window[i] < window[i - 1]]
    avg_gain, avg_loss = sum(gains) / n, sum(losses) / n
    if avg_loss == 0:
        return 100.0 if avg_gain else None
    return 100 - 100 / (1 + avg_gain / avg_loss)


def compute(closes: Sequence[float], benchmark_closes: Sequence[float] | None = None) -> dict | None:
    """closes/benchmark_closes: oldest-to-newest, most recent price last."""
    if len(closes) < 20:
        return None
    out = {
        "momentum_21d": momentum(closes, 21),
        "momentum_63d": momentum(closes, 63),
        "volatility_21d_annualized": volatility(closes, min(21, len(closes) - 1)),
        "zscore_vs_own_history": zscore(closes),
        "drawdown_from_recent_high": drawdown_from_high(closes),
        "rsi_14": rsi(closes, min(14, len(closes) - 1)),
    }
    if benchmark_closes and len(benchmark_closes) >= 22:
        bench_mom = momentum(benchmark_closes, 21)
        if out["momentum_21d"] is not None and bench_mom is not None:
            out["relative_return_21d_vs_benchmark"] = out["momentum_21d"] - bench_mom
    return {k: round(v, 4) for k, v in out.items() if v is not None}


def anomaly_flags(signals: dict) -> list[str]:
    """Plain-English call-outs for the more extreme readings. Thresholds are deliberately loose
    (these are prompts for a closer look, not trade signals on their own)."""
    flags: list[str] = []
    z = signals.get("zscore_vs_own_history")
    if z is not None and abs(z) >= 2:
        flags.append(f"Price is {abs(z):.1f} standard deviations {'above' if z > 0 else 'below'} "
                     "its own recent average.")
    dd = signals.get("drawdown_from_recent_high")
    if dd is not None and dd <= -0.20:
        flags.append(f"Down {abs(dd):.0%} from its recent high.")
    rsi_v = signals.get("rsi_14")
    if rsi_v is not None and (rsi_v >= 80 or rsi_v <= 20):
        flags.append(f"RSI(14) at {rsi_v:.0f} ({'overbought' if rsi_v >= 80 else 'oversold'} territory).")
    mom = signals.get("momentum_21d")
    if mom is not None and abs(mom) >= 0.25:
        flags.append(f"Moved {mom:+.0%} over the last ~21 trading days.")
    return flags


def compute_for_ticker(conn, ticker: str, day: date, n: int = 200) -> dict | None:
    from desk import config, db

    closes = [c["close"] for c in db.recent_closes(conn, ticker, day, n)]
    bench_closes = (None if ticker == config.BENCHMARK
                     else [c["close"] for c in db.recent_closes(conn, config.BENCHMARK, day, n)])
    return compute(closes, bench_closes)
