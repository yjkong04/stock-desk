# Modeling Methodology

## Current status: no model exists yet

Nothing in this file describes a trained or deployed model. Phase 3 of `CLAUDE.md` §12
("Quantitative Modeling") hasn't started. This document exists now so the rules below are
agreed *before* any model work begins, not retrofitted afterward.

What already exists, and is reusable once Phase 3 starts:

- `desk/signals.py` — price-based features (momentum, volatility, z-score vs. own history,
  drawdown-from-high, RSI, SPY-relative return), pure functions, unit-tested. These are plugged
  into the paper-trading LLM's prompt today, not into any trained model.
- `desk/scorecard.py::calibration_score` — a Brier-score calibration check comparing the
  paper-trading LLM's stated confidence against realized outcomes. Not a predictive model; a
  retrospective check on an existing process. A useful pattern to reuse for evaluating any future
  forecasting model's calibration too.

## Mandatory validation rules (CLAUDE.md §5)

Any model added to this project — baseline or otherwise — must follow these, enforced by
`qa-reviewer` before integration:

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
coverage. Directional accuracy is never reported alone (CLAUDE.md §5: a model can be right about
direction often while still producing poor returns).

For any strategy built on top of a model: cumulative return, annualized return/volatility, Sharpe
ratio, Sortino ratio, max drawdown, turnover, transaction costs.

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
