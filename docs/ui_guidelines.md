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
- Green and red mean right/wrong, gain/loss, Yes/No. A stock or portfolio line is a heavy ink line and
  SPY is a thinner grey one.

## Look

- **The band.** Every page opens with a full-width yellow band holding the menu and the page's main thing: the
  call to answer, the practice round, the race, or a title. A page fills it with `render_hero`; without one it
  gets its title and intro. After a practice guess the band turns green or red.
- **One thing at a time.** Play stages a single call; the other open ones are tickers above it.
- **The case beside the buttons.** Thesis, first risk, data warnings and the AI's record stay visible next to
  Yes and No, never behind a click.
- **Type.** Archivo, bundled in `static/fonts` with its license, condensed and heavy for headlines. Never load a
  font from the internet: the dashboard makes no requests just to draw itself.
- **Sections.** Below the band, a thick rule and a big heading, not boxes. White panels only on the band.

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
