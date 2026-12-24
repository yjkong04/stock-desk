# Dashboard and UX Guidelines

Owned primarily by the `frontend-engineer` agent. The dashboard should be clean, modern, and
analytical — prioritize interpretability over visual complexity.

## Main navigation

The top row holds only the four pages of the game: Play, Practice, Scorecard, Portfolio. Everything else
sits under **More**, grouped by what it is for: Watchlist, Research, Screening; Holdings; Models, Run log.
A new page goes under More unless it is part of the daily loop. `app.py` lists them in `MAIN` and `MORE`.

Each page is a real `st.Page` with its own address (`/scorecard`), so reload and the back button work. Only
the open page runs, so a page must not rely on another having run first. Give every keyed input
`persist_state="session"`, or its value (including unsaved text) is lost when the reader changes pages.

## The game

The look and interaction take cues from prediction markets such as Kalshi (one question per card, a
small two-line chart, Yes/No buttons, a ticket that spells out the stakes). Don't copy its name, logo,
typeface or exact colors.

- A call is a question with a checkable answer. Yes approves the AI's proposal, No rejects it.
- Points reward being right, never activity: right and wrong are worth the same, and No scores like
  Yes. Don't add rewards for trading more, trading bigger, or opening the app daily.
- Show the AI's measured hit rate, or say there isn't one yet. Never invent odds.
- Practice rounds use stored real prices and stay separate from the score and the ledger.
- Green and red mean right/wrong, gain/loss, Yes/No. In charts, see Look below.

## Look

Modeled on how Kalshi's product is laid out (looked at live on 2026-12-24), without its name, logo or typeface.

- White page, hairline borders, 16px card corners, pill buttons, condensed 30px headings. No color bands, no
  oversized headlines: Yejin rejected both.
- **Play is a market page.** Tile and question, a two-line chart with dotted grid and values on the right, then
  open calls as rows with one bold number and outlined Yes / No pills. The ticket sits beside it and nothing is
  committed until Lock in pick. The bold number is the stock's gap to SPY and is labeled as that; it is not a chance.
- **No side is preselected** on the ticket, so the page never leans toward trading.
- **The Scorecard is a leaderboard page**: a points chart, ranked columns, then groups of calls as rows with a bar
  and a percentage pill.
- **Other pages reuse those parts**: a main column with a card beside it (Practice, Portfolio, Watchlist, Holdings,
  Research), a filter rail on the left (Screening), and one item per row with its number on the right. Building
  blocks are in `desk/ui/components.py`: `market_head`, `fact_row`, `option_row`.
- On a phone-width window the side card moves below, and long rows wrap instead of squeezing.
- Charts: green for the subject (stock, portfolio, you), blue for SPY or the rival. Always name both in a legend.
- Archivo is bundled in `static/fonts` with its license. Never load a font from the internet.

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
