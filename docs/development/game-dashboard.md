# Game-style dashboard

## What was asked

Make the dashboard interactive, like a game with stocks, taking inspiration from Kalshi's design.

## What it does

The app already had a game in it: the AI makes a call, you accept or refuse it, and the market settles
who was right. The redesign puts that loop first.

| Screen | What you do | Where the numbers come from |
|---|---|---|
| Play | Answer Yes or No to each open AI call, then follow it until it settles | `desk/game.py`, `portfolio.decide` |
| Practice | Guess whether a hidden stock beat SPY over the next 21 sessions | `desk/practice.py`, stored prices |
| Scorecard | See your points against simple rivals on the same calls | `desk/game.py`, `desk/scorecard.py` |

## Decisions

- **Yes = approve, No = reject.** The decision, the paper trade and the nightly job are unchanged.
- **Scores are derived, not stored.** `game.settled_picks` reads `proposals` and `outcomes`. Past
  decisions therefore count from day one, and no database migration is needed. The alternative, a points
  table, could drift from the real record.
- **Symmetric points** (10, 20 and 30 at 1 week, 1 month and 3 months). If wrong picks cost nothing,
  picking more would always pay, which is the habit a trading game shouldn't teach.
- **No odds.** Kalshi's percentage is a market price. This app has no market, so a card shows how often
  past calls at the same confidence were right, and only from 10 settled calls up.
- **Only the open tab renders** (`st.tabs(on_change="rerun")`, hence `streamlit>=1.67`). Before, every
  click ran all ten pages, including Research's live lookups.

## Limits

- The three checkpoints of one pick overlap in time, and calls on the same stock are related, so 30
  results are worth less evidence than 30 independent ones.
- A pick is judged from the open after the call, like the Scorecard. A late approval that fills a day
  later is judged on the same clock, not on its own fill price.
- Returns are price only, without dividends.
- Practice draws from stocks followed today, so companies that failed or were dropped are missing.

## How to check it yourself

Pick one row under "Latest results" and look up its proposal in `data/desk.db`:
`SELECT ticker_return - spy_return FROM outcomes WHERE proposal_id = ? AND horizon = '1w'`. For a buy, a
positive number means Yes was right. `tests/test_game.py` lists every combination.
