import pytest

from desk.models import evaluation, training


def _row(**overrides):
    base = {
        "momentum_21d": 0.01,
        "momentum_63d": 0.02,
        "volatility_21d_annualized": 0.2,
        "zscore_vs_own_history": 0.5,
        "drawdown_from_recent_high": -0.05,
        "rsi_14": 55.0,
        "relative_return_21d_vs_benchmark": 0.01,
        "label_excess_return": 0.03,
    }
    base.update(overrides)
    return base


def test_feature_matrix_drops_rows_missing_any_feature():
    rows = [_row(), _row(rsi_14=None), _row()]
    X, y, kept = training.feature_matrix(rows)
    assert len(X) == 2
    assert len(y) == 2
    assert len(kept) == 2
    assert all(len(row) == len(training.FEATURE_KEYS) for row in X)


def test_feature_matrix_empty_when_all_rows_incomplete():
    X, y, kept = training.feature_matrix([_row(momentum_21d=None)])
    assert X == [] and y == [] and kept == []


def test_baseline_predict_fn_matches_historical_average_return():
    train_rows = [_row(label_excess_return=0.10), _row(label_excess_return=0.20)]
    test_rows = [_row(label_excess_return=999)]  # label on a test row is irrelevant to the prediction
    out = training.baseline_predict_fn(train_rows, test_rows)
    assert out[0]["predicted_label"] == pytest.approx(0.15)


def test_linear_predict_fn_returns_none_when_training_data_too_thin():
    out = training.linear_predict_fn([_row()], [_row()])
    assert out[0]["predicted_label"] is None


def test_linear_predict_fn_fits_and_predicts_on_a_learnable_signal():
    # same trivial 2x relationship as the Ridge test -- unregularized OLS should recover it
    # at least as closely as Ridge does, since there's no penalty pulling the fit toward zero.
    train_rows = [_row(momentum_21d=m, label_excess_return=2 * m) for m in
                  [-0.05, -0.03, -0.01, 0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06]]
    test_rows = [_row(momentum_21d=0.02, label_excess_return=0.04)]

    out = training.linear_predict_fn(train_rows, test_rows)

    assert out[0]["predicted_label"] is not None
    assert out[0]["predicted_label"] == pytest.approx(0.04, abs=0.01)


def test_linear_predict_fn_skips_test_rows_missing_a_feature():
    train_rows = [_row(momentum_21d=m, label_excess_return=2 * m) for m in range(-5, 5)]
    test_rows = [_row(rsi_14=None)]
    out = training.linear_predict_fn(train_rows, test_rows)
    assert out[0]["predicted_label"] is None


def test_ridge_predict_fn_returns_none_when_training_data_too_thin():
    out = training.ridge_predict_fn([_row()], [_row()])
    assert out[0]["predicted_label"] is None


def test_ridge_predict_fn_fits_and_predicts_on_a_learnable_signal():
    # label is exactly 2x momentum_21d -- a trivial, perfectly learnable relationship, so a
    # correctly-wired Ridge fit should get close to it (not exact, since it's regularized).
    train_rows = [_row(momentum_21d=m, label_excess_return=2 * m) for m in
                  [-0.05, -0.03, -0.01, 0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06]]
    test_rows = [_row(momentum_21d=0.02, label_excess_return=0.04)]

    out = training.ridge_predict_fn(train_rows, test_rows, alpha=0.1)

    assert out[0]["predicted_label"] is not None
    assert out[0]["predicted_label"] == pytest.approx(0.04, abs=0.03)


def test_ridge_predict_fn_skips_test_rows_missing_a_feature():
    train_rows = [_row(momentum_21d=m, label_excess_return=2 * m) for m in range(-5, 5)]
    test_rows = [_row(rsi_14=None)]
    out = training.ridge_predict_fn(train_rows, test_rows)
    assert out[0]["predicted_label"] is None


def test_ridge_and_baseline_both_satisfy_walk_forward_evaluate_interface():
    rows = []
    for d in range(1, 13):
        date = f"2026-01-{d:02d}"
        rows.append({**_row(momentum_21d=0.01 * d, label_excess_return=0.02 * d),
                     "date": date, "label_end_date": date, "ticker": "AAPL"})
        rows.append({**_row(momentum_21d=-0.01 * d, label_excess_return=-0.02 * d),
                     "date": date, "label_end_date": date, "ticker": "MSFT"})

    baseline_result = evaluation.walk_forward_evaluate(rows, training.baseline_predict_fn, n_folds=3)
    linear_result = evaluation.walk_forward_evaluate(rows, training.linear_predict_fn, n_folds=3)
    ridge_result = evaluation.walk_forward_evaluate(
        rows, lambda tr, te: training.ridge_predict_fn(tr, te, alpha=0.5), n_folds=3,
    )

    assert baseline_result["n_folds_run"] == 3
    assert linear_result["n_folds_run"] == 3
    assert ridge_result["n_folds_run"] == 3


def test_pooled_metrics_weights_by_n_scored_not_fold_count():
    result = {"folds": [
        {"metrics": {"mae": 0.0, "rmse": 0.0, "directional_accuracy": None, "mean_rank_correlation": None,
                     "n_scored": 1}},
        {"metrics": {"mae": 0.10, "rmse": 0.10, "directional_accuracy": None, "mean_rank_correlation": None,
                     "n_scored": 9}},
    ]}
    pooled = training.pooled_metrics(result)
    assert pooled["n_scored_total"] == 10
    assert pooled["mae"] == pytest.approx(0.09)  # 9x weight on the 0.10 fold, not a plain average of 0.0/0.10
    assert pooled["directional_accuracy"] is None


def test_pooled_metrics_none_when_nothing_scored():
    result = {"folds": [{"metrics": {"mae": None, "rmse": None, "directional_accuracy": None,
                                      "mean_rank_correlation": None, "n_scored": 0}}]}
    pooled = training.pooled_metrics(result)
    assert pooled == {"n_scored_total": 0, "mae": None, "rmse": None,
                      "directional_accuracy": None, "mean_rank_correlation": None}


def test_compare_to_baseline_detects_a_model_that_is_strictly_worse():
    # Neither linear nor Ridge has anything to learn from (momentum_21d is pure noise relative
    # to the label) and both add extra variance from a small fold, so neither should beat the
    # baseline's exact mean here.
    rows = []
    for d in range(1, 13):
        date = f"2026-01-{d:02d}"
        rows.append({**_row(momentum_21d=((-1) ** d) * 0.01, label_excess_return=0.03),
                     "date": date, "label_end_date": date, "ticker": "AAPL"})
        rows.append({**_row(momentum_21d=((-1) ** (d + 1)) * 0.01, label_excess_return=0.03),
                     "date": date, "label_end_date": date, "ticker": "MSFT"})

    comparison = training.compare_to_baseline(rows, n_folds=3)
    assert comparison["baseline"]["pooled"]["mae"] == pytest.approx(0.0, abs=1e-9)
    assert comparison["linear_beats_baseline"] is False
    assert comparison["ridge_beats_baseline"] is False


def test_compare_to_baseline_none_when_not_enough_data_to_compare():
    comparison = training.compare_to_baseline([], n_folds=3)
    assert comparison["linear_beats_baseline"] is None
    assert comparison["ridge_beats_baseline"] is None
