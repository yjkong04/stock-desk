"""The mandatory first forecast, per `CLAUDE.md` SS3C: a historical-average-return baseline.

`CLAUDE.md` is explicit that a more complex model (Ridge/Lasso, then Random Forest, then
gradient boosting) is only kept if it beats this out-of-sample -- so this has to exist and be
evaluated before any regression model counts as "working," not as an afterthought comparison.

The one subtlety: even a baseline this simple can leak if done carelessly. "The historical
average" must mean the average of labels from dates *strictly before* the one being predicted,
not the average over the whole dataset (which would let a day in March see the average return
of days in November). `predict_expanding_mean` walks dates in order and only ever averages what
came earlier -- the same point-in-time discipline `desk/features/price_features.py` already
applies to feature construction.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Sequence


def historical_average_return(labels: Sequence[float]) -> float | None:
    """Plain mean. None for an empty sequence -- never fabricated as 0."""
    return statistics.fmean(labels) if labels else None


def predict_expanding_mean(rows: Sequence[dict], label_key: str = "label_excess_return") -> list[dict]:
    """Attach a `predicted_label` to each row: the mean of every label from a strictly earlier
    date, pooled across whichever tickers already have a date in `rows` (consistent with
    `price_features.build_dataset`'s cross-sectional pooling).

    Rows sharing `rows[0]`'s earliest date get `predicted_label: None` -- there's no prior history
    yet to average, so no prediction is offered rather than guessing.

    Does not mutate `rows`; returns new dicts with one key added.
    """
    by_date: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_date[row["date"]].append(row)

    out: list[dict] = []
    prior_labels: list[float] = []
    for d in sorted(by_date):
        prediction = historical_average_return(prior_labels)
        for row in by_date[d]:
            out.append({**row, "predicted_label": prediction})
        prior_labels.extend(row[label_key] for row in by_date[d])
    return out
