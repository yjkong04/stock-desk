"""Small return / risk calculations used by the dashboard."""
from __future__ import annotations

from collections.abc import Sequence


def total_return(values: Sequence[float]) -> float | None:
    if len(values) < 1 or values[0] == 0:
        return None
    return values[-1] / values[0] - 1


def moving_average(values: Sequence[float], n: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(values)):
        if i < n - 1:
            out.append(None)
        else:
            window = values[i - n + 1:i + 1]
            out.append(sum(window) / n)
    return out


def max_drawdown(values: Sequence[float]) -> float:
    peak, worst = None, 0.0
    for v in values:
        peak = v if peak is None or v > peak else peak
        if peak:
            worst = min(worst, v / peak - 1)
    return worst
