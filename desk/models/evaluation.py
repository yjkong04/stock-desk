"""Walk-forward chronological evaluation, per `CLAUDE.md` SS5.

Two independent pieces:

- `walk_forward_splits`: turns a list of dates into a sequence of (train, test) date splits
  where `train` only ever contains dates strictly before `test`, and each successive split moves
  the training window forward -- the chronological-split requirement CLAUDE.md treats as a hard
  rule, not a preference (never a random train/test split for time-series data).
- Metric functions (`mae`, `rmse`, `directional_accuracy`, `mean_rank_correlation`): read-only
  comparisons between an `actual_key` and a `predicted_key` on a list of row dicts. Rows with no
  prediction (e.g. the baseline's first date, which has no prior history) are excluded from the
  metric, not treated as a zero error.

`walk_forward_evaluate` wires the two together behind a `predict_fn(train_rows, test_rows) ->
test_rows_with_predictions` callback, so the exact same harness scores
`desk.models.baselines.predict_expanding_mean` today and a regression model later -- neither this
module nor its caller needs to change when the model does.

Given how little price history exists right now (see `docs/PROJECT_STATUS.md`), the number of
folds actually achievable is small. `walk_forward_evaluate`'s result always reports
`n_folds_requested` next to `n_folds_run` so a caller can never present a thin backtest as if it
were a robust one -- "no silent caps" from `CLAUDE.md` SS15 applies here.
"""
from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence


def walk_forward_splits(dates: Sequence[str], n_folds: int) -> list[tuple[list[str], list[str]]]:
    """n_folds (train, test) splits over the unique, sorted values in `dates`. Each split's test
    dates are the chunk of dates immediately after its train dates; each successive split's train
    dates include everything from every earlier split's train and test combined (expanding
    window). Returns [] if there isn't enough date variety to form even one fold -- never returns
    a degenerate split."""
    unique_dates = sorted(set(dates))
    if n_folds < 1 or len(unique_dates) < n_folds + 1:
        return []

    chunk_size = len(unique_dates) // (n_folds + 1)
    if chunk_size < 1:
        return []

    chunks = [unique_dates[i * chunk_size:(i + 1) * chunk_size] for i in range(n_folds)]
    chunks.append(unique_dates[n_folds * chunk_size:])  # remainder folded into the final test chunk

    splits: list[tuple[list[str], list[str]]] = []
    train: list[str] = []
    for i in range(n_folds):
        train = train + chunks[i]
        splits.append((list(train), list(chunks[i + 1])))
    return splits


def _scored_pairs(rows: Sequence[dict], actual_key: str, predicted_key: str) -> list[tuple[float, float]]:
    return [(r[actual_key], r[predicted_key]) for r in rows if r.get(predicted_key) is not None]


def mae(rows: Sequence[dict], actual_key: str = "label_excess_return",
        predicted_key: str = "predicted_label") -> float | None:
    pairs = _scored_pairs(rows, actual_key, predicted_key)
    return statistics.fmean(abs(a - p) for a, p in pairs) if pairs else None


def rmse(rows: Sequence[dict], actual_key: str = "label_excess_return",
         predicted_key: str = "predicted_label") -> float | None:
    pairs = _scored_pairs(rows, actual_key, predicted_key)
    return statistics.fmean((a - p) ** 2 for a, p in pairs) ** 0.5 if pairs else None


def directional_accuracy(rows: Sequence[dict], actual_key: str = "label_excess_return",
                          predicted_key: str = "predicted_label") -> float | None:
    """Fraction of scored rows where the predicted sign matches the actual sign. CLAUDE.md SS5
    warns this alone can look good while the strategy loses money -- always report it alongside
    `mae`/`rmse`, never in place of them."""
    pairs = _scored_pairs(rows, actual_key, predicted_key)
    if not pairs:
        return None
    return sum(1 for a, p in pairs if (a >= 0) == (p >= 0)) / len(pairs)


def _ranks(values: Sequence[float]) -> list[float]:
    """1-indexed average ranks (ties share the mean of their rank positions)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 2:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    denom_x = sum((x - mx) ** 2 for x in xs)
    denom_y = sum((y - my) ** 2 for y in ys)
    if denom_x == 0 or denom_y == 0:
        return None
    numerator = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return numerator / (denom_x * denom_y) ** 0.5


def mean_rank_correlation(rows: Sequence[dict], date_key: str = "date",
                           actual_key: str = "label_excess_return",
                           predicted_key: str = "predicted_label") -> float | None:
    """Average Spearman rank correlation between predicted and actual return, computed separately
    *within each date* across the tickers scored that day, then averaged across dates. This asks
    "did it at least rank the tickers in the right order on a given day" rather than "did it get
    the magnitude right" -- a weaker but still meaningful question when MAE/RMSE are poor. Dates
    with fewer than 2 scored tickers (no ranking is possible with one point) are skipped."""
    by_date: dict[str, list[tuple[float, float]]] = {}
    for r in rows:
        if r.get(predicted_key) is None:
            continue
        by_date.setdefault(r[date_key], []).append((r[actual_key], r[predicted_key]))

    correlations = []
    for pairs in by_date.values():
        if len(pairs) < 2:
            continue
        actual_ranks = _ranks([a for a, _ in pairs])
        predicted_ranks = _ranks([p for _, p in pairs])
        corr = _pearson(actual_ranks, predicted_ranks)
        if corr is not None:
            correlations.append(corr)
    return statistics.fmean(correlations) if correlations else None


def evaluate(rows: Sequence[dict], actual_key: str = "label_excess_return",
             predicted_key: str = "predicted_label", date_key: str = "date") -> dict:
    """All four metrics plus how many rows actually had a prediction to score, so a caller can see
    when a metric is being computed over a handful of rows."""
    scored = _scored_pairs(rows, actual_key, predicted_key)
    return {
        "n_rows": len(rows),
        "n_scored": len(scored),
        "mae": mae(rows, actual_key, predicted_key),
        "rmse": rmse(rows, actual_key, predicted_key),
        "directional_accuracy": directional_accuracy(rows, actual_key, predicted_key),
        "mean_rank_correlation": mean_rank_correlation(rows, date_key, actual_key, predicted_key),
    }


def walk_forward_evaluate(
    rows: Sequence[dict],
    predict_fn: Callable[[list[dict], list[dict]], list[dict]],
    n_folds: int,
    date_key: str = "date",
    label_end_key: str = "label_end_date",
) -> dict:
    """Run `predict_fn(train_rows, test_rows)` across `n_folds` walk-forward splits of `rows` and
    score each fold's test predictions with `evaluate`.

    A row's label is a return that ends `horizon` days after its date. Near the end of the training
    window that is inside the test period, so those rows are left out of training: when the test
    period began, their outcome wasn't known yet. Every row must say when its label ends.

    `n_folds_run` may be less than `n_folds_requested` (0, in the worst case) if `rows` doesn't
    span enough distinct dates -- always surfaced explicitly rather than silently returning fewer
    results than asked for.
    """
    dates = [r[date_key] for r in rows]
    splits = walk_forward_splits(dates, n_folds)

    folds = []
    for train_dates, test_dates in splits:
        train_set, test_set = set(train_dates), set(test_dates)
        train_rows = [r for r in rows if r[date_key] in train_set and r[label_end_key] < test_dates[0]]
        test_rows = [r for r in rows if r[date_key] in test_set]
        predicted_test_rows = predict_fn(train_rows, test_rows)
        folds.append({
            "train_dates": sorted({r[date_key] for r in train_rows}),
            "test_dates": test_dates,
            "metrics": evaluate(predicted_test_rows, date_key=date_key),
        })

    return {"n_folds_requested": n_folds, "n_folds_run": len(folds), "folds": folds}
