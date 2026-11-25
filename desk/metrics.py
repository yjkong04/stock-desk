"""Small return / risk calculations used by the dashboard."""
from __future__ import annotations

from collections.abc import Sequence


def total_return(values: Sequence[float]) -> float | None:
    if len(values) < 1 or values[0] == 0:
        return None
    return values[-1] / values[0] - 1


def max_drawdown(values: Sequence[float]) -> float:
    peak, worst = None, 0.0
    for v in values:
        peak = v if peak is None or v > peak else peak
        if peak:
            worst = min(worst, v / peak - 1)
    return worst
