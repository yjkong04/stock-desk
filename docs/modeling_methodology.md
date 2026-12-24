# Modeling Methodology

## Current status (2026-12-03): v1 price-only models evaluated — neither beats the baseline

Phase 3 of `CLAUDE.md` §12 has a working pipeline (`desk/features/price_features.py` →
`desk/models/{baselines,training,evaluation}.py`), now covering both of `CLAUDE.md`'s first two
real models: plain linear regression and Ridge regression. **Neither beats the
historical-average baseline** on the data available today. This is a negative result,
documented rather than hidden, per `CLAUDE.md` §5 ("document negative results rather than hiding
them"). No forecast is shown anywhere in the dashboard yet — only the evaluation itself, on the
Model Performance tab — because shipping a model-generated prediction without evidence it beats
the baseline would violate `CLAUDE.md` §10.

Linear regression was added specifically to answer a question the original Ridge-only result
left open: *was Ridge's `alpha=1.0` regularization actively hurting it, or is there just not much
real signal in these price features at this horizon?* Comparing unregularized OLS against Ridge
on the same folds answers that directly — see "Superseded evaluation" below.

### What exists

- `desk/signals.py` — price-based features (momentum, volatility, z-score vs. own history,
  drawdown-from-high, RSI, SPY-relative return), pure functions, unit-tested. Also plugged into
  the paper-trading LLM's prompt (unrelated usage).
- `desk/scorecard.py::calibration_score` — a Brier-score calibration check on the paper-trading
  LLM's stated confidence, unrelated to the model below but a useful pattern to reuse for a
  future forecasting model's calibration too.
- `desk/features/price_features.py::build_dataset` — pooled, cross-sectional, point-in-time-safe
  training rows built only from `signals.compute()` (no fundamentals — see "Scope" below).
- `desk/models/baselines.py::historical_average_return` — the required baseline.
- `desk/models/training.py` — `baseline_predict_fn`, `linear_predict_fn` (plain unregularized
  linear regression), `ridge_predict_fn` (Ridge regression), all with standardized features fit
  on train only, and `compare_to_baseline` (runs all three through walk-forward evaluation and
  reports whether each model actually beat the baseline).
- `desk/models/evaluation.py` — chronological walk-forward splits and MAE/RMSE/directional
  accuracy/rank-correlation metrics, always reporting `n_folds_run` next to `n_folds_requested`.
- `desk/ui/pages/model_performance_page.py` (the "Model Performance" tab) — renders the above
  live against the real database, with no live forecast.

### Scope (v1)

- **Price-only features.** Fundamentals are excluded: `desk/fetch/edgar.py` fetches live with no
  persisted as-of/filing date, so labeling historical rows with current fundamentals would be
  look-ahead leakage (`CLAUDE.md` §4/§5). Out of scope until fundamentals snapshots carry real
  as-of metadata — a data-engineering task, not a modeling one.
- **1-week horizon only** (`config.HORIZONS["1w"]`, 5 trading days). 1-month/3-month are deferred
  until more nightly price history accumulates (see "Superseded evaluation" below for why).
- **Pooled cross-sectionally** across the watchlist rather than one model per ticker, since each
  ticker alone has too few rows to fit anything meaningful.

### Corrected evaluation (run 2026-12-24)

The 2026-12-03 run below had a leak. Each label is a 5-day forward return, so training rows from the last few
days before a test period were labeled with prices from inside it. `walk_forward_evaluate` now leaves out
every training row whose label ends on or after the first test day (`label_end_date`). The benchmark
window is also matched to the ticker's own dates; no row in this data had a gap there.

Same 20 tickers, 2,586 rows, 132 trading days (2026-06-08 → 2026-12-14), 5 of 5 folds run:

| Model | Rows scored | MAE | RMSE | Directional accuracy | Rank correlation |
|---|---:|---:|---:|---:|---:|
| Historical-average baseline | 2,200 | 0.0359 | 0.0501 | 51.7% | n/a (constant prediction) |
| Linear regression (unregularized) | 1,320 | 0.0370 | 0.0507 | 51.7% | -0.006 |
| Ridge regression (alpha=1.0) | 1,320 | 0.0371 | 0.0508 | 51.4% | -0.007 |

**The verdict is unchanged: neither model beats the baseline.** On the same dates as the 2026-12-03 run, removing
the leak cut the rank correlation from about 0.05 to 0.01, so most of the faint ranking signal reported then
came from the leak.

### Superseded evaluation (run 2026-12-03, against the real `data/desk.db`)

Reproduce with: `price_features.build_dataset(conn, tickers, horizon=config.HORIZONS["1w"])` →
`training.compare_to_baseline(rows, n_folds=5)`, with `tickers` = the 20-ticker watchlist (every
`db.active_watchlist(conn)` entry except `SPY`), at the time of this run.

- **Data**: 20 tickers + SPY benchmark. Pooling across tickers gives 2,306 feature rows across
  118 distinct trading days (2026-06-08 → 2026-11-23).
- **Walk-forward**: `n_folds_requested=5`, `n_folds_run=5` (the data supports exactly 5 — see
  PROJECT_STATUS.md's data check).
- **Pooled metrics across all 5 folds, weighted by rows scored per fold**:

  | Model | Rows scored | MAE | RMSE | Directional accuracy | Rank correlation |
  |---|---:|---:|---:|---:|---:|
  | Historical-average baseline | 1,980 | 0.0354 | 0.0491 | 52.7% | n/a (constant prediction) |
  | Linear regression (unregularized) | 1,220 | 0.0366 | 0.0492 | 47.7% | 0.050 |
  | Ridge regression (alpha=1.0) | 1,220 | 0.0369 | 0.0494 | 48.1% | 0.050 |

- **Verdict: neither linear regression nor Ridge beats the baseline.** Both have MAE/RMSE
  essentially tied with (slightly worse than) the baseline, and both have directional accuracy
  below 50% — worse than a coin flip, and worse than the baseline's 52.7%.
- **Why linear regression was added, and what it answers**: the original Ridge-only result left
  open whether Ridge's `alpha=1.0` penalty was itself making things worse (over-shrinking toward
  zero) versus the features just not carrying much signal at this horizon. Comparing unregularized
  OLS against Ridge on the identical folds settles this: linear regression's MAE (0.0366) is
  marginally *better* than Ridge's (0.0369), and their directional accuracy and rank correlation
  are both nearly identical. If regularization were the problem, removing it should have helped
  noticeably more than this. **Conclusion: the bottleneck is weak signal in these price-only
  features at a 1-week horizon with this much history, not over-regularization.** This argues
  against spending the next modeling effort on more regularization tuning (e.g. Lasso, different
  alpha values) and toward either more/better features (which v1 deliberately excludes
  fundamentals from, pending point-in-time persistence) or more history before drawing further
  conclusions.
- **Why linear/Ridge scored fewer rows than the baseline (1,220 vs. 1,980)**: `momentum_63d`
  needs 63 trading days of prior history, which doesn't exist yet for the earliest ~2 of the 5
  folds' training windows — both models genuinely have nothing to train on there and correctly
  return no prediction rather than guessing. This will resolve on its own as more nightly history
  accumulates; it is not a bug.
- **Caveat on all of the above**: 118 distinct trading days and 5 folds is a thin sample.
  Directional accuracy near 50% for all three models is also consistent with there being no real
  signal here yet at this horizon, not necessarily with a flawed model. Re-run this evaluation
  periodically as history grows; don't treat the current numbers as final.

## Mandatory validation rules

Any model added to this project — baseline or otherwise — must follow these, enforced by
`qa-reviewer` before integration (CLAUDE.md's "Prevent data leakage" rule is the umbrella
version of all of this):

1. **No random train/test splits.** Time-series data must be split chronologically.
2. **No future information in historical features.** A feature computed "as of" day T must be
   calculable using only data available by day T.
3. **No revised financial data treated as historically available.** If a reported figure was
   later restated, the model must see what was knowable at the time, not the restated version.
4. **No fitting preprocessing on the full dataset before splitting** (scalers, imputers, etc.).
5. **Walk-forward validation**, not a single train/test split, where the data allows it: train →
   evaluate on the next period → advance the window → repeat.
6. **A held-out final test period**, left untouched until the very end, when data volume allows.

## Required evaluation metrics

For return predictions: MAE, RMSE, directional accuracy, rank correlation, prediction-interval
coverage. Directional accuracy is never reported alone — a model can be right about direction
often while still producing poor returns.

For any strategy built on top of a model: cumulative return, annualized return/volatility, Sharpe
ratio, Sortino ratio, max drawdown, turnover, transaction costs.

## Backtesting requirements

Any backtest built on top of a model must account for: transaction costs, slippage assumptions,
dividends, stock splits, survivorship bias, look-ahead bias, delisted companies where relevant,
and realistic rebalancing. Always distinguish theoretical model performance from realistic
simulated investment performance — they are not the same number.

## Required baselines

Every model must be compared against, at minimum:
- Historical average return.
- Buy-and-hold.
- The relevant benchmark (SPY, per `desk/config.py::BENCHMARK`).

A more complex model is only kept if it beats these by a margin that isn't just backtest noise.

## Reproducibility

Once a model exists, this file must record, per model version: the exact feature list and their
definitions, the training window, the evaluation window(s), the evaluation results (including
negative ones), and the random seed if any randomness is involved. A forecast must be
reproducible from what's written here plus the code — not from memory of "what we tried."
