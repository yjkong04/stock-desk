# Architecture

## Technology stack

Python backend, Streamlit frontend. Libraries introduced as needed, not all upfront: pandas,
NumPy, Plotly/Altair, scikit-learn, XGBoost/LightGBM (when justified), yfinance + provider SDKs,
SQLite, Pydantic for validation, pytest, python-dotenv.

## Architecture principles

- Separate data collection from analysis, analysis from ML, business logic from the Streamlit UI.
- Keep components independently testable.
- Avoid duplicating calculations — one source of truth per metric (`desk/metrics.py`,
  `desk/signals.py`, etc.).
- Type hints where appropriate; consistent error handling; configuration outside business logic.
- Don't place the entire application inside `app.py`.

## Decision: extend, don't fork

`CLAUDE.md` originally sketched a separate `stock-predictor/` project tree (its own `app.py`,
`pages/`, `src/`). We decided against that — see `docs/decisions/0001-extend-existing-structure.md`.
The research/prediction dashboard is being built **inside** the existing `stock-desk` structure below,
reusing its Streamlit shell, SQLite cache, and price fetcher rather than duplicating them.

## Current structure

```
stock-desk/
├── app.py                    # Streamlit entrypoint; routes to desk/ui/pages/*
├── nightly.py                 # Nightly paper-trading job (unrelated to the research dashboard,
│                               #   but shares the same prices table and fetch layer)
│
├── desk/
│   ├── db.py                  # SQLite schema + every query ("source of truth" data layer)
│   ├── config.py               # Settings (paths, API keys, horizons, model names)
│   ├── metrics.py               # total_return, max_drawdown — small pure functions
│   ├── signals.py                # Price-based quant signals: momentum, volatility, z-score,
│   │                              #   drawdown, RSI, SPY-relative return (pure functions, unit-tested)
│   ├── scorecard.py                # Outcome tracking + calibration (Brier score)
│   ├── game.py                       # Picks, points, streaks, leaderboard: derived from proposals +
│   │                                  #   outcomes, never stored
│   ├── practice.py                   # Practice rounds built from stored prices
│   ├── analyst.py                   # LLM-based per-ticker analysis (paper-trading only)
│   ├── splits.py                       # Stock splits: stores fetched prices as they really traded
│   ├── portfolio.py, rules.py, ...    # Paper-trading ledger logic
│   │
│   ├── fetch/
│   │   ├── prices.py            # yfinance (primary) → Stooq (fallback) historical prices
│   │   ├── edgar.py              # SEC EDGAR filings/fundamentals
│   │   ├── news.py                # Finnhub company news
│   │   └── macro.py               # FRED macro series
│   │
│   └── ui/
│       ├── theme.py             # Visual tokens (colors, fonts)
│       ├── charts.py             # Altair chart presets
│       ├── components.py        # Reusable layout pieces (cards, etc.)
│       ├── guard.py             # Enforces localhost-only binding
│       └── pages/                # One module per dashboard page, `render(conn, now) -> None`
│
├── data/
│   ├── desk.db                 # SQLite database (gitignored)
│   └── raw/<date>/              # Nightly snapshots of what the LLM saw (gitignored)
│
├── scripts/dashboard_check/     # Opens a throwaway copy in a browser and checks it on made-up data.
│                                #   world.py holds the expected figures and never imports desk/
│
└── tests/                       # pytest, one file per `desk/` module roughly
```

## Where new Phase-1+ work belongs

| Kind of code | Location | Precedent |
|---|---|---|
| New price/fundamentals provider | `desk/fetch/` | `desk/fetch/prices.py` |
| New calculation (ratio, signal, score) | `desk/<name>.py`, pure functions over plain data | `desk/metrics.py`, `desk/signals.py` |
| New dashboard page | `desk/ui/pages/<name>_page.py`, `render(conn, now)` | `desk/ui/pages/scorecard_page.py` |
| New chart style | `desk/ui/charts.py`, matching the existing Altair theme | — |
| Documentation of a provider | `docs/data_sources.md` | — |
| Documentation of a model/feature | `docs/modeling_methodology.md` | — |

## Known schema notes

- `prices (ticker, date, open, close, adj_close, source)` — `open`/`close` are **as traded**
  (not adjusted for splits or dividends), used by the paper-trading ledger to match what a real fill
  would have paid. Providers don't serve them that way; `desk/splits.py::store_prices` converts them,
  and is the only path the nightly job uses to write prices. `adj_close` is
  **dividend/split-adjusted**, added for research use (total return, drawdown), and is `NULL`
  for rows from providers that don't supply it (currently: the Stooq fallback). See
  `docs/decisions/0002-adjusted-close-schema.md`.

- `splits (ticker, ex_date, ratio, source)` — `ratio` is new shares per old share. Never applied to
  stored rows: `db.split_factor` is used at read time by `portfolio.positions`, `portfolio.cost_basis`,
  `scorecard`, `db.recent_closes` and `db.latest_close_on_or_before`.
- `split_checks (ticker, checked_through)` — through which day a ticker's stored prices are known to be
  as traded. No row means "refetch this ticker's whole stored history on the next run", which is how
  databases from before splits were handled get repaired. See `docs/decisions/0008-stock-splits.md`.

## Not yet built

Fundamentals storage/ratios, the forecasting/ML pipeline, stock screening, and portfolio
optimization do not exist yet (Phases 2–6 of `CLAUDE.md` §12). This document will be updated
as each is added — do not let it drift from the real code.
