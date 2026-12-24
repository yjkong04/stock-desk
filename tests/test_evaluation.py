import pytest

from desk.models import baselines, evaluation


def _row(date, ticker, actual):
    return {"date": date, "label_end_date": date, "ticker": ticker, "label_excess_return": actual}


def test_walk_forward_splits_expanding_window():
    dates = [f"2026-01-{d:02d}" for d in range(1, 10)]  # 9 unique dates
    splits = evaluation.walk_forward_splits(dates, n_folds=2)

    assert len(splits) == 2
    train0, test0 = splits[0]
    train1, test1 = splits[1]
    assert train0 == dates[0:3]
    assert test0 == dates[3:6]
    assert train1 == dates[0:6]  # expands to include the previous test chunk
    assert test1 == dates[6:9]  # remainder folded into the final test chunk


def test_walk_forward_splits_empty_when_not_enough_dates():
    assert evaluation.walk_forward_splits(["2026-01-01", "2026-01-02"], n_folds=5) == []
    assert evaluation.walk_forward_splits([], n_folds=1) == []


def test_mae_and_rmse_skip_unscored_rows():
    rows = [
        {"label_excess_return": 0.10, "predicted_label": 0.08},
        {"label_excess_return": 0.20, "predicted_label": None},  # no prediction -- excluded
    ]
    assert evaluation.mae(rows) == pytest.approx(0.02)
    assert evaluation.rmse(rows) == pytest.approx(0.02)
    assert evaluation.mae([{"label_excess_return": 0.1, "predicted_label": None}]) is None


def test_directional_accuracy():
    rows = [
        {"label_excess_return": 0.05, "predicted_label": 0.01},   # both positive -- correct
        {"label_excess_return": -0.05, "predicted_label": 0.01},  # mismatched signs -- wrong
    ]
    assert evaluation.directional_accuracy(rows) == pytest.approx(0.5)
    assert evaluation.directional_accuracy([]) is None


def test_mean_rank_correlation_perfect_ranking():
    rows = [
        _row("2026-01-01", "AAPL", 0.30) | {"predicted_label": 0.9},
        _row("2026-01-01", "MSFT", 0.10) | {"predicted_label": 0.1},
        _row("2026-01-01", "TSLA", 0.20) | {"predicted_label": 0.5},
    ]
    assert evaluation.mean_rank_correlation(rows) == pytest.approx(1.0)


def test_mean_rank_correlation_skips_dates_with_fewer_than_two_scored():
    rows = [_row("2026-01-01", "AAPL", 0.1) | {"predicted_label": 0.1}]
    assert evaluation.mean_rank_correlation(rows) is None


def test_evaluate_reports_scored_vs_total():
    rows = [
        {"date": "2026-01-01", "label_excess_return": 0.1, "predicted_label": 0.1},
        {"date": "2026-01-02", "label_excess_return": 0.2, "predicted_label": None},
    ]
    result = evaluation.evaluate(rows)
    assert result["n_rows"] == 2
    assert result["n_scored"] == 1


def test_walk_forward_evaluate_runs_baseline_end_to_end():
    rows = []
    for d in range(1, 13):  # 12 unique dates, two tickers each
        date = f"2026-01-{d:02d}"
        rows.append(_row(date, "AAPL", 0.01 * d))
        rows.append(_row(date, "MSFT", -0.01 * d))

    def predict_fn(train_rows, test_rows):
        pred = baselines.historical_average_return([r["label_excess_return"] for r in train_rows])
        return [{**r, "predicted_label": pred} for r in test_rows]

    result = evaluation.walk_forward_evaluate(rows, predict_fn, n_folds=3)

    assert result["n_folds_requested"] == 3
    assert result["n_folds_run"] == 3
    for fold in result["folds"]:
        assert fold["metrics"]["n_scored"] > 0  # every test row got a prediction from training data


def test_walk_forward_evaluate_reports_fewer_folds_run_when_data_is_thin():
    rows = [_row("2026-01-01", "AAPL", 0.1), _row("2026-01-02", "AAPL", 0.2)]
    result = evaluation.walk_forward_evaluate(rows, lambda tr, te: te, n_folds=5)
    assert result["n_folds_requested"] == 5
    assert result["n_folds_run"] == 0
    assert result["folds"] == []


def test_walk_forward_leaves_out_training_rows_whose_label_ends_in_the_test_period():
    dates = [f"2026-01-{d:02d}" for d in range(1, 13)]
    # A 2-day label: the row for day 1 is only settled on day 3.
    rows = [_row(d, "AAPL", 0.01) | {"label_end_date": dates[i + 2]} for i, d in enumerate(dates[:-2])]
    trained_on = []

    def predict_fn(train_rows, test_rows):
        trained_on.append((max(r["label_end_date"] for r in train_rows), min(r["date"] for r in test_rows)))
        return test_rows

    result = evaluation.walk_forward_evaluate(rows, predict_fn, n_folds=2)
    assert len(trained_on) == 2
    assert all(last_label < test_start for last_label, test_start in trained_on)
    assert result["folds"][0]["train_dates"] == dates[:1]  # days 2 and 3 end on days 4 and 5; testing starts on day 4
