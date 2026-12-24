# Dashboard and UX Guidelines

Owned primarily by the `frontend-engineer` agent. The dashboard should be clean, modern, and
analytical — prioritize interpretability over visual complexity.

## Main navigation

Play, Practice, Scorecard, Portfolio, Watchlist, Research, Screening, Models, Holdings, Run log.
`app.py` lists them in `PAGES`. Only the open tab renders, so a page must not rely on another
page having run first. Give every keyed input `persist_state="session"`, or its value (including
unsaved text) is lost when the reader switches tabs.

## The game

The look and interaction take cues from prediction markets such as Kalshi (one question per card, a
small two-line chart, Yes/No buttons, a ticket that spells out the stakes). Don't copy its name, logo,
typeface or exact colors.

- A call is a question with a checkable answer. Yes approves the AI's proposal, No rejects it.
- Points reward being right, never activity: right and wrong are worth the same, and No scores like
  Yes. Don't add rewards for trading more, trading bigger, or opening the app daily.
- Show the AI's measured hit rate, or say there isn't one yet. Never invent odds.
- Practice rounds use stored real prices and stay separate from the score and the ledger.
- Green and red mean right/wrong, gain/loss, Yes/No. A stock or portfolio line is blue and SPY is grey.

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
