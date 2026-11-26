# stock-desk

A local, private research desk. Every night Claude reviews a watchlist and proposes
**paper** trades. You approve or reject each one, and everything is measured against
simply holding SPY. Nothing is hosted and nothing touches a real brokerage account.

The point is to learn, not to make money: does an AI stock picker, or your judgement
on top of it, beat an index fund once costs are counted honestly?

## Quick start

```bash
uv sync                                   # install (Python 3.13, uv)
cp .env.example .env                      # then fill in the three values in .env
./run-dashboard.sh                        # open http://127.0.0.1:8501, add tickers on Watchlist
uv run python nightly.py                  # one manual run
uv run python scripts/install_launchd.py  # prints the commands to turn the schedule on
```

Put your keys in **`.env`**, never in `.env.example`. `.env` is gitignored; `.env.example` is committed.

| Setting | Where to get it |
|---|---|
| `FINNHUB_API_KEY` | free at finnhub.io/register (company news) |
| `FRED_API_KEY` | free at fred.stlouisfed.org (rates, CPI, jobs) |
| `SEC_USER_AGENT` | your name and email, which the SEC asks automated clients to send; sent only to sec.gov |

## How it works

```
 launchd (12:00am nightly, 10:00am retry)
        │
        ▼
 nightly.py ─ fetch ─► prices · SEC filings · news · macro ─► data/raw/<date>/  (what the AI saw)
        │
        ├─► paper ledger: fill approved trades at the open → mark to market → score old calls vs SPY
        ├─► Claude (one call per ticker, no tools, JSON only)
        ├─► hard rules in code: 20% position cap, no shorting, no leverage, cited sources must be real
        ▼
   data/desk.db  ◄──── app.py (Streamlit, 127.0.0.1 only): reads everything, writes only your decisions
                          └─ Holdings tab: reads your Fidelity CSV at view time; never stored or sent
```

- **The nightly job does the work but decides nothing.** Claude suggests trades. Code enforces the rules and rejects any proposal that cites a source the job didn't fetch. If one ticker fails, the others still run, and the 10am retry redoes only the failed tickers.
- **SQLite is the single source of truth.** Positions and cash are derived from the fills, so they can't drift out of sync.
- **Two privacy boundaries.** Claude never sees your real holdings, and the dashboard refuses to run on any address other than this Mac.

| Piece | File(s) |
|---|---|
| Settings (models, limits, paths) | `desk/config.py` |
| Data sources | `desk/fetch/` (prices, edgar, news, macro, bundle) |
| AI step | `desk/analyst.py`, which uses Sonnet per ticker and Opus for the nightly digest |
| Rules, ledger, scorecard | `desk/rules.py`, `desk/portfolio.py`, `desk/scorecard.py` |
| Nightly job / schedule | `nightly.py`, `scripts/install_launchd.py` |
| Dashboard | `app.py`, `desk/ui/` |
| Real holdings (private) | `desk/holdings.py`, `desk/ui/pages/holdings_page.py` |

## How to use it

**Treat it as a 3-month experiment.**

- **Every morning before 9:30am ET (about 2 minutes).** Read the Brief. Approve or reject each proposal and **always fill in the "Why?" note**, because those notes are the learning data. Approved trades fill at that morning's open. Undecided proposals expire after 2 trading days.
- **Watchlist.** Keep 10–20 companies you genuinely want to understand, across different sectors. Avoid churning it; frequent changes make the scorecard hard to read.
- **Weekly.** Check the Scorecard. Ignore any group with fewer than ~20 calls. The 1-month and 3-month horizons matter more than 1-week.
- **After ~3 months, answer three questions:**
  1. Did the AI's calls beat SPY?
  2. Did your approved calls beat the AI's unfiltered calls?
  3. Were high-confidence calls actually better than low-confidence ones?

  "No" to all three is the most likely result, and it's a useful one: it's evidence for keeping real money in index funds.
- **Don't let paper results steer real money** until the scorecard earns it, and even then only small play money.

## Upkeep

| What | How |
|---|---|
| Check last night's run | Run log tab, or `tail data/logs/nightly.log data/logs/nightly.err.log` |
| Make sure the Mac is awake at midnight | Leave it on or asleep (not shut down), or run `sudo pmset repeat wakeorpoweron MTWRFSU 23:55:00` |
| Refresh Holdings | Drop a new Fidelity positions export into the Finance folder |
| Fund fees on Holdings | Add rows to `data/expense_ratios.csv` (`ticker,expense_ratio_pct`) |
| Claude usage | Roughly one Sonnet call per ticker plus one Opus call per night; trim the watchlist if you hit limits |
| Turn the schedule off | `launchctl bootout gui/$(id -u)/com.stockdesk.nightly && rm ~/Library/LaunchAgents/com.stockdesk.nightly.plist` |
| Run tests | `uv run pytest -q` |

## Known limitations (v1)

- Prices are unadjusted. A stock split distorts that ticker's paper position and scorecard.
- Insider trades are listed as Form 4 filings (date and link), not parsed amounts.
- Free news gives headlines and short summaries, not full articles.
- The scheduled run needs your Mac awake. Missed nights show as "Missed" on the Brief.
