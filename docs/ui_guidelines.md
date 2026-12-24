# Dashboard and UX Guidelines

Owned primarily by the `frontend-engineer` agent. The dashboard should be clean, modern, and
analytical — prioritize interpretability over visual complexity.

## Main navigation

1. Overview
2. Stock Discovery
3. Stock Analysis
4. Predictions
5. Portfolio
6. Model Performance

## Design

- Streamlit multipage navigation, matching the existing `desk/ui/pages/*.py` page-module pattern.
- Charts via the existing Altair preset style (`desk/ui/charts.py`) — don't introduce a second
  charting library without discussing it first.
- Clear metric cards, interactive filters, sortable tables, historical comparison charts,
  consistent formatting (`desk/ui/theme.py`).

## Visualizations

Every chart must answer a specific analytical question — avoid decorative charts that add no
information. Useful chart types: historical prices, cumulative returns, revenue/earnings trends,
margin trends, valuation multiples over time, actual vs. predicted returns, prediction
distributions, portfolio allocation, correlation matrices, efficient frontiers, drawdowns.

## Transparency

Every metric should ideally expose: a definition, its calculation method, its source, its
reporting period, and how to interpret it. A user should be able to see why a stock got a
particular score or forecast — never a bare number with no path to the underlying evidence.
