---
name: design-principles
description: Durable tradeoffs, defaults, and hard invariants for stock-desk decisions.
---

# Design principles

**Tradeoffs.** Prefer reliable data and correct math over sophisticated ML or polished UI. Prefer readable, small functions over clever abstraction. Extend the existing `desk/` layout rather than forking a parallel app.

**Defaults.** One source of truth per metric. Separate fetch from analysis from UI. Put new calculations in pure `desk/*.py` modules; put pages under `desk/ui/pages/`. Type-hint and unit-test anything that moves money-shaped numbers. Log API failures, missing data, refreshes, model runs, backtests, and unexpected errors. Teach as you build — explain alternatives and limits, don't just ship.

**Hard invariants.** Never fabricate missing financial values, including silent zeros or averages. Never peek at unavailable future data in backtests: period end, filing date, and public-availability date differ. Never random-split time series or fit transforms before the split. Never present a forecast as fact, guarantee returns, treat past performance as a promise, confuse correlation with causation, auto-trade, or hide material risk. Show evidence, limitations, and risks beside any model-generated buy/sell call. Label historical data, model estimates, analyst estimates, and user assumptions separately. Keep API keys in `.env` and `.env.example` current. Never commit secrets or expose them in the UI or logs.
