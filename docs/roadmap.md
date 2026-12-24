# Development Roadmap

Phase goals and deliverables. For current progress against these phases, see
`docs/PROJECT_STATUS.md` — that file is the live tracker; this one is the stable plan.

Do not attempt every phase simultaneously.

## Phase 1: Foundation and Data Collection

Python environment, Streamlit app, initial project structure, historical US stock price data,
ticker search, price charts, basic caching.

Deliverable: a working dashboard where you can search a stock and inspect historical performance.

## Phase 2: Fundamental Analysis

Financial statements, key ratios, historical revenue/earnings, valuation metrics, initial
fundamental scoring framework (`docs/scoring_methodology.md`).

Deliverable: a stock research page with financial health, growth, valuation, profitability.

## Phase 3: Quantitative Modeling

Historical return datasets, feature engineering, baseline forecasting models, chronological
validation, statistical/ML model comparison, prediction visualizations (`docs/modeling_methodology.md`).

Deliverable: a transparent forecasting system with multiple horizons and documented performance.

## Phase 4: Stock Screening

Configurable filters, combined fundamental + quantitative criteria, ranking, company comparison
(`docs/application_scope.md` §A).

Deliverable: a stock discovery tool.

## Phase 5: Portfolio Analysis

Manual portfolio entry, performance calculation, diversification analysis, risk metrics,
benchmark comparison (`docs/application_scope.md` §D).

Deliverable: a portfolio monitoring dashboard.

## Phase 6: Advanced Research

Potential additions, only when there's a clear reason: walk-forward backtesting, portfolio
optimization, macro analysis, sector-relative valuation, more advanced ML models, automated
report summaries, thesis tracking, model monitoring.
