"""Wires `price_features` -> a model -> `evaluation.walk_forward_evaluate`, per `CLAUDE.md` SS3C's
"start simple, compare against a baseline" progression:

1. `baseline_predict_fn` -- the historical-average-return baseline from `desk/models/baselines.py`.
2. `ridge_predict_fn` -- Ridge regression on the price-only features from `desk/signals.py`.

Both are `predict_fn(train_rows, test_rows) -> test_rows_with_predictions` callables, so either
can be dropped into `evaluation.walk_forward_evaluate` unchanged. Ridge (L2-regularized linear
regression) is step 3 in CLAUDE.md's model list and the first one actually fit from data; it's
used ahead of plain linear regression because several of these features are correlated by
construction (momentum_21d and momentum_63d both move with a sustained trend), and Ridge shrinks
all coefficients instead of letting collinearity blow up a few of them -- a cheap first defence
against overfitting a ~2,600-row pooled sample.

Preprocessing discipline: the feature scaler is fit on `train_rows` only, inside each fold, and
only *applied* (not re-fit) to `test_rows`. Fitting it on the full dataset before splitting is
exactly the leakage CLAUDE.md SS5 prohibits ("fitting preprocessing transformations on the entire
dataset before splitting") -- it would let the test fold's own feature distribution influence
how training data gets scaled.
"""
from __future__ import annotations

from collections.abc import Sequence

from desk.models import baselines, evaluation

FEATURE_KEYS = [
    "momentum_21d",
    "momentum_63d",
    "volatility_21d_annualized",
    "zscore_vs_own_history",
    "drawdown_from_recent_high",
    "rsi_14",
    "relative_return_21d_vs_benchmark",
]


def feature_matrix(rows: Sequence[dict], feature_keys: Sequence[str] = FEATURE_KEYS,
                    label_key: str = "label_excess_return") -> tuple[list[list[float]], list[float], list[dict]]:
    """(X, y, kept_rows) for every row where *all* of `feature_keys` are present.

    A row missing even one feature (e.g. `relative_return_21d_vs_benchmark`, which needs 22 days
    of benchmark history and so is absent for a ticker's earliest eligible rows) is dropped
    rather than imputed -- consistent with never silently filling a missing value elsewhere in
    this codebase. `kept_rows` lets a caller map each matrix row back to its original dict.
    """
    X: list[list[float]] = []
    y: list[float] = []
    kept_rows: list[dict] = []
    for row in rows:
        vector = [row.get(key) for key in feature_keys]
        if any(v is None for v in vector):
            continue
        X.append(vector)
        y.append(row[label_key])
        kept_rows.append(row)
    return X, y, kept_rows


def baseline_predict_fn(train_rows: list[dict], test_rows: list[dict],
                         label_key: str = "label_excess_return") -> list[dict]:
    """Adapts `baselines.historical_average_return` to the `predict_fn` interface
    `evaluation.walk_forward_evaluate` expects: every test row in a fold gets the same prediction,
    the plain mean of that fold's training labels."""
    prediction = baselines.historical_average_return([r[label_key] for r in train_rows])
    return [{**r, "predicted_label": prediction} for r in test_rows]


def ridge_predict_fn(train_rows: list[dict], test_rows: list[dict], alpha: float = 1.0,
                      feature_keys: Sequence[str] = FEATURE_KEYS,
                      label_key: str = "label_excess_return") -> list[dict]:
    """Ridge regression, standardized features (mean 0 / unit variance), fit on `train_rows`,
    applied to `test_rows`. Test rows that are missing a feature, or that arrive when training
    data is too thin to fit anything meaningful, get `predicted_label: None` -- never a guess.
    """
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler

    X_train, y_train, _ = feature_matrix(train_rows, feature_keys, label_key)
    out = [{**r, "predicted_label": None} for r in test_rows]
    if len(X_train) < 2:
        return out

    scaler = StandardScaler().fit(X_train)  # fit on train only -- see module docstring
    model = Ridge(alpha=alpha).fit(scaler.transform(X_train), y_train)

    X_test, _, kept_test_rows = feature_matrix(test_rows, feature_keys, label_key)
    if not X_test:
        return out
    predictions = model.predict(scaler.transform(X_test))

    predicted_by_id = {id(row): float(pred) for row, pred in zip(kept_test_rows, predictions)}
    return [{**r, "predicted_label": predicted_by_id.get(id(r))} for r in test_rows]


_METRIC_KEYS = ("mae", "rmse", "directional_accuracy", "mean_rank_correlation")


def pooled_metrics(result: dict) -> dict:
    """Collapse a `evaluation.walk_forward_evaluate` result into one number per metric, weighting
    each fold by how many rows it actually scored (`n_scored`) rather than averaging folds
    unweighted, since folds don't all score the same number of rows."""
    folds = result["folds"]

    def weighted(key: str) -> float | None:
        scored = [(f["metrics"][key], f["metrics"]["n_scored"]) for f in folds if f["metrics"][key] is not None]
        total_weight = sum(w for _, w in scored)
        if total_weight == 0:
            return None
        return sum(v * w for v, w in scored) / total_weight

    return {"n_scored_total": sum(f["metrics"]["n_scored"] for f in folds),
            **{key: weighted(key) for key in _METRIC_KEYS}}


def compare_to_baseline(rows: list[dict], n_folds: int, alpha: float = 1.0) -> dict:
    """Run the same walk-forward evaluation for both the historical-average baseline and Ridge,
    per `CLAUDE.md` SS3C's "a complex model is only kept if it beats the baseline" rule.

    `beats_baseline` is computed from the actual pooled metrics (lower MAE *and* lower RMSE than
    the baseline), not hardcoded -- so it reflects whatever the real data currently shows, and
    flips automatically if it stops being true (or starts being true) as more price history
    accumulates. `None` means there isn't enough scored data from either model to compare yet.
    """
    baseline_result = evaluation.walk_forward_evaluate(rows, baseline_predict_fn, n_folds)
    ridge_result = evaluation.walk_forward_evaluate(rows, lambda tr, te: ridge_predict_fn(tr, te, alpha), n_folds)
    baseline_pooled = pooled_metrics(baseline_result)
    ridge_pooled = pooled_metrics(ridge_result)

    beats_baseline = None
    if baseline_pooled["mae"] is not None and ridge_pooled["mae"] is not None:
        beats_baseline = ridge_pooled["mae"] < baseline_pooled["mae"] and ridge_pooled["rmse"] < baseline_pooled["rmse"]

    return {
        "baseline": {"result": baseline_result, "pooled": baseline_pooled},
        "ridge": {"result": ridge_result, "pooled": ridge_pooled},
        "ridge_beats_baseline": beats_baseline,
    }
