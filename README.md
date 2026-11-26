# stock-desk

A local, private research desk. Every night Claude reviews a watchlist and proposes
**paper** trades; you approve or reject them; everything is measured against SPY.
Nothing is hosted and nothing touches a real brokerage account.

## Setup
1. `uv sync`
2. `cp .env.example .env` and fill in the three values.
3. `./run-dashboard.sh` (it binds to 127.0.0.1 only), then add tickers on the Watchlist tab.
4. Dry run: `uv run python nightly.py`
5. Schedule: `uv run python scripts/install_launchd.py` and follow what it prints.

## Known limitations (v1)
- Prices are unadjusted. A stock split distorts that ticker's paper position and scorecard.
- Insider trades are listed as Form 4 filings (date and link), not parsed amounts.
- Free news gives headlines and short summaries, not full articles.
