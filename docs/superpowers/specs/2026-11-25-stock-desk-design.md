# stock-desk — Design Spec

**Date:** 2026-11-25
**Status:** Draft, awaiting review
**Effort estimate:** ~1 week to a working nightly version (v1). Proper backtesting is a separate ~1 month follow-up, out of scope here.

## 1. Purpose

A local, private dashboard where an AI acts as a research analyst / stock picker for a **paper (simulated) portfolio**. Every night it reviews a watchlist and proposes trades with written reasoning; the user approves or rejects each one. Everything is benchmarked against simply holding SPY.

The goal is **learning**, not making money: finding out whether AI-picked trades, and the user's filtering of them, beat an index fund once costs are honestly counted.

### Non-goals (v1)

- No real trades. The app never connects to a brokerage and never places orders. Real money stays in index funds; any real "play money" trades are placed by the user, by hand, outside this app.
- No hosting or deployment. It runs on the user's Mac only.
- No intraday data. Daily bars only.
- No backtesting engine. v1 *records* point-in-time data so backtesting can be built later.
- No AI analysis of real holdings (see §6).

## 2. Decisions made during design

| Decision | Choice | Why |
|---|---|---|
| Scope | Watchlist + paper portfolio + private real-holdings view | User wants both; local-only keeps holdings private |
| Hosting | Local only, on the Mac | Real holdings data must not leave the machine |
| Update cadence | Once per night | Enough for learning; checking more often encourages over-trading |
| Run time | **12:00am** local (ET), retry at **10:00am** | The Mac is more likely to be awake at midnight; closing prices are final by then. The retry falls after the open, so retry proposals always fill at the next day's open |
| Look and feel | Calm, editorial, minimal. Inspired by the general style of modern consumer investing apps, using no third-party branding (see §4a) | Encourages slow, deliberate decisions instead of trading on impulse |
| Who trades | AI proposes, user approves | User learns by judging the AI's reasoning |
| AI backend | Claude Code headless (`claude -p`), **Opus** model, on the user's subscription | No separate API bill; Opus for quality since it runs off-hours |
| Stack | Python: nightly job + SQLite + Streamlit | One language; pandas is ready for later backtesting |

## 3. Architecture

```
~/dev/stock-desk/
├── desk/
│   ├── config.py      settings: watchlist path, starting capital, limits, schedule
│   ├── db.py          SQLite schema + access helpers (data/desk.db, gitignored)
│   ├── calendar.py    NYSE trading-day logic (pandas_market_calendars)
│   ├── fetch/
│   │   ├── prices.py  yfinance, falls back to Stooq; daily OHLC for watchlist + SPY
│   │   ├── edgar.py   SEC EDGAR: company facts (XBRL), new filings, Form 4 insider trades
│   │   ├── news.py    Finnhub company news (free tier)
│   │   └── macro.py   FRED: 10y yield, CPI, unemployment, fed funds
│   ├── snapshot.py    writes raw responses to data/raw/YYYY-MM-DD/ (point-in-time record)
│   ├── analyst.py     builds per-ticker prompt, runs claude -p, validates JSON
│   ├── rules.py       hard portfolio rules enforced in code
│   ├── portfolio.py   paper ledger: proposals, approvals, fills, positions, cash, mark-to-market
│   ├── scorecard.py   outcome tracking for every proposal at 1w / 1m / 3m vs SPY
│   ├── holdings.py    reads the Fidelity CSV at view time; local calculations only
│   └── ui/
│       ├── theme.py   injects design tokens + CSS, hides default Streamlit chrome
│       ├── components.py  cards, stat blocks, pills, status dot, proposal card
│       └── charts.py  Altair chart presets (equity vs SPY, price, sparkline)
├── nightly.py         the scheduled job (see §5)
├── app.py             Streamlit dashboard (see §4)
├── .streamlit/config.toml   base theme (colors, font)
├── static/fonts/      bundled font files, so the dashboard makes no font requests online
├── launchd/
│   └── com.stockdesk.nightly.plist   12:00am run + 10:00am retry
├── data/              gitignored: desk.db, raw/ snapshots, logs
└── tests/
```

**Boundaries:** the nightly job is the only writer of market data, proposals and run records. The dashboard reads everything and writes only approve/reject decisions, notes, watchlist edits and settings. `holdings.py` is imported only by the Holdings tab.

## 4. Dashboard (Streamlit, six tabs + run log)

1. **Morning Brief:** last run's status banner (OK / partial / MISSED in red); SPY's previous-day move; 10y yield and any macro release from FRED; count of pending proposals; a short AI digest of overnight changes across the watchlist.
2. **Proposals:** one card per proposal with ticker, buy/sell, size as % of the paper portfolio, thesis, evidence with links to fetched sources, risks, confidence (low/medium/high), and "what would make me wrong". Approve / Reject buttons plus an optional one-line note. Approved trades fill at the next market open. Undecided proposals expire after 2 trading days.
3. **Paper Portfolio:** positions, cash, trade log; equity curve against SPY from the same start date and value; total return, return vs SPY, max drawdown. Starting capital defaults to **$25,000** and can be changed in settings before the first trade.
4. **Scorecard:** every proposal, including rejected and expired ones, tracked at +1 week, +1 month and +3 months against SPY over the same window. It answers:
   - Do the AI's calls beat SPY?
   - Do the user's approvals beat the AI's unfiltered calls?
   - Are high-confidence calls better than low-confidence ones (calibration)?
5. **Watchlist:** add or remove tickers (max 25). Per-ticker page: price chart, EDGAR fundamentals (revenue, margins, debt, cash flow), insider trades, history of past AI summaries.
6. **Holdings (private):** see §6.
7. **Run Log:** each run's start and end, status, per-ticker success or failure, and errors.

## 4a. Design guidelines

**Direction:** calm, editorial minimalism in the style of modern consumer investing apps. Lots of white space, big confident numbers, serif headlines, near-black and warm off-white, very little colour. It should feel like reading a well-designed financial newsletter, not a trading terminal. The visual calm is deliberate: the app exists to make slow, considered decisions, so nothing should look urgent or exciting.

**No borrowed branding.** The look is *inspired by* that general style. The app uses no other company's name, logo, wordmark, proprietary typefaces, illustrations or icons.

### Principles
1. **One idea per card.** Each card answers one question ("How am I doing vs SPY?"). Nothing gets crammed in.
2. **The number is the hero.** Key figures are large and set in the serif display face. Labels are small and grey.
3. **Colour means something.** Green and red appear only on gain/loss figures and status dots, never as backgrounds or big blocks.
4. **Nothing in the interface is urgent.** No flashing, no confetti, no countdown timers, no alarming banners. A failed run gets a small red dot and plain words.
5. **Plain language.** Sentence case everywhere, no jargon in labels ("Worst drop from a peak", with the term "max drawdown" in a tooltip).

### Tokens

| Token | Value | Use |
|---|---|---|
| `bg` | `#FAF8F5` warm off-white | Page background |
| `surface` | `#FFFFFF` | Cards |
| `ink` | `#16161A` | Primary text, primary buttons |
| `ink-muted` | `#6E6B66` | Labels, secondary text |
| `hairline` | `#E9E5DF` | Card borders, dividers |
| `gain` | `#1F7A55` muted green | Positive numbers, OK status dot |
| `loss` | `#B4432F` muted brick red | Negative numbers, failed/missed status dot |
| `warn` | `#B98222` muted amber | Partial run, late, incomplete-data labels |
| `benchmark` | `#A9A49C` warm grey | SPY line on every chart |

Light theme only in v1.

### Typography
- **Display (serif):** Source Serif 4 (open licence), bundled locally. Used for page titles and hero numbers.
- **UI (sans):** Inter (open licence), bundled locally, with tabular figures turned on (`font-variant-numeric: tabular-nums`) wherever numbers line up in a column.
- **Scale:** hero number 44px / page title 32px / card title 18px / body 15px / label 13px. Line height 1.4 for body text.

### Layout and components
- **Content column:** centred, max width 960px, 32px side padding (16px below 640px wide).
- **Cards:** white surface, 1px hairline border, 16px corner radius, 24–28px padding, no shadow (or a barely visible one at most). 16px gap between cards.
- **Buttons:** fully rounded pills. Primary = solid ink with white text (Approve). Secondary = hairline outline (Reject). No other button styles.
- **Stat block:** small grey label above a large serif number, with the change underneath in gain/loss colour with a +/− sign ("+$412.30 · +1.65%").
- **Status dot:** an 8px circle in gain/warn/loss next to a short plain sentence ("Last night's run finished at 12:14am").
- **Tabs:** text tabs with a 2px ink underline on the active one, replacing Streamlit's default tab look.
- **Proposal card:** ticker and action as the title ("Buy NVDA · 8% of portfolio"), the thesis as a short paragraph, evidence as a quiet list of linked sources, risks and "what would make me wrong" in muted text, confidence as a small pill, Approve/Reject pills bottom right.
- **Hidden Streamlit defaults:** the hamburger menu, footer, "Deploy" button and default header bar are hidden.

### Charts (Altair)
- One thin line (2px, `ink`) for the portfolio and a thinner (1.5px) `benchmark`-grey line for SPY. A very light area fill under the portfolio line is optional.
- No gridlines, no chart border, minimal axes (small grey labels, no axis lines).
- A time-range pill row above each chart: 1W · 1M · 3M · 1Y · All.
- Hover shows one tooltip with date, portfolio value and SPY value.
- Sparklines on watchlist rows: 60px wide, no axes, coloured by whether the last 30 days were up or down.

### Numbers and copy
- Money: `$12,345.67`; under $10 keeps 2 decimals, and large hero values may drop cents.
- Percentages: 2 decimals with a sign (`+1.65%`, `−0.42%`), using a real minus sign (−).
- Dates: "Nov 25" within the current year, "Nov 25, 2025" otherwise; times as "12:14am".
- Empty states say what to do next ("No proposals tonight. The AI saw nothing worth changing.").

### Implementation notes
- `.streamlit/config.toml` sets base colours and font; `desk/ui/theme.py` injects the rest as CSS through `st.markdown(..., unsafe_allow_html=True)`.
- Custom CSS targets Streamlit's generated class names, which can change between versions. Pin the Streamlit version in `requirements.txt` and keep all CSS in one file so it can be fixed in one place.
- Fonts are served from `static/fonts/`, so the dashboard makes no requests to external font servers.

## 5. Nightly flow (`nightly.py`)

1. **12:00am:** launchd starts the job. A lock file stops two runs from overlapping.
2. **Trading-day check:** run only if the previous calendar day was an NYSE trading day. Otherwise exit with status `skipped`.
3. **Record fills:** trades approved before that day's open fill at that day's **open** price. A trade approved after the open fills at the next trading day's open. Paper fills ignore commissions but apply a configurable slippage of 0.05% (default).
4. **Fetch:** prices (watchlist + SPY), EDGAR filings and Form 4s since the last successful run, Finnhub news from the last 24h, FRED series. Every raw response is saved under `data/raw/YYYY-MM-DD/` before parsing.
5. **Mark to market:** update positions, the equity curve, the SPY benchmark, and any scorecard outcomes that have come due.
6. **Analyze:** per ticker, one `claude -p --model opus --output-format json` call with **all tools disabled**. The prompt holds only data fetched in step 4, the current paper portfolio, and the ticker's last 3 summaries. The output is validated against a pydantic schema: summary, action (buy/sell/hold), size_pct, thesis, evidence[] (each with url and claim), risks[], confidence, invalidation.
7. **Apply rules (code, not AI):**
   - long only: no short selling, no leverage
   - no single position above 20% of portfolio value
   - cash can never go negative
   - a sell can't exceed the shares held

   Proposals that break a rule are resized or dropped, with the reason stored and shown.
8. **Digest:** one final Opus call writes the Morning Brief digest from the per-ticker summaries.
9. **Finish:** write the run record and send a macOS notification ("N proposals ready" or "Run failed: …").

**10:00am retry:** if the midnight run is missing, failed or partial, the retry runs steps 4–9 for the missing tickers only. The retry always finishes after the 9:30am ET open, so its proposals are always labelled **late**, and approving one fills it at the next trading day's open.

## 6. Privacy: real holdings

- `holdings.py` reads `~/Documents/Finance/fidelity/*.csv` (newest file) **each time the Holdings tab is opened**. Nothing from it is written to SQLite, logs, snapshots or the repo.
- **No AI runs on holdings.** No holdings data is ever included in a prompt or sent over the network.
- The Holdings tab shows allocation, concentration, position sizes, and fee flags for funds with a known high expense ratio (a small local lookup table of expense ratios maintained in the repo). Account numbers are never displayed.
- The paper portfolio and real holdings are never mixed in any view or calculation.

## 7. Safety against bad AI output

- **Prompt injection:** news and filings are untrusted text. Claude runs with no tools, so it can't act; it can only return JSON, which is validated before use.
- **Made-up sources:** every `evidence.url` must match a URL fetched that night. A proposal citing anything else is rejected and logged.
- **Made-up numbers:** the dashboard shows prices and fundamentals from fetched data, never numbers retyped by the AI.
- **No path to real money:** the app has no brokerage integration. Paper trades exist only in SQLite.

## 8. Error handling

| Failure | Behavior |
|---|---|
| Price source down | Fall back to Stooq. If both fail, skip mark-to-market for the night and label it in the run log |
| EDGAR / Finnhub / FRED down | Continue. The prompt states which data is missing, and the proposal is labelled "incomplete data" |
| Claude usage limit or CLI error | Mark the ticker failed and the run partial. The 10:00am retry picks it up |
| Invalid JSON from Claude | Retry once, then mark the ticker failed |
| Mac asleep at 12:00am | launchd runs the job on wake. Proposals finished after the open are labelled late |
| Lock file present | Exit immediately. A lock older than 6h is treated as stale and removed |

## 9. Data model (SQLite)

- `watchlist(ticker, added_at, active)`
- `runs(id, started_at, finished_at, kind[nightly|retry], status[ok|partial|failed|skipped], notes)`
- `run_tickers(run_id, ticker, status, error)`
- `summaries(id, run_id, ticker, as_of_date, summary_json)`
- `proposals(id, run_id, ticker, action, size_pct, thesis, evidence_json, risks_json, confidence, invalidation, rule_adjustment, status[pending|approved|rejected|expired], decided_at, decision_note, late)`
- `fills(id, proposal_id, ticker, side, shares, price, filled_on)`
- `positions(ticker, shares, avg_cost)` (derived from fills; stored for speed)
- `equity(date, portfolio_value, cash, spy_value)`
- `outcomes(proposal_id, horizon[1w|1m|3m], ticker_return, spy_return, measured_on)`
- `settings(key, value)`

## 10. Testing

- **Tests written first (pytest) for the parts that must be exactly right:** ledger fills and cash, position limits and rule enforcement, fill timing around the open, market-calendar edge cases (holidays, early closes), scorecard math, schema validation, evidence-URL check.
- **Fetchers:** tested against recorded fixture responses; no network in tests.
- **Analyst:** tested with a fake `claude` runner; tests never use the subscription.
- **Holdings:** tested with a synthetic CSV in `tests/fixtures/`, never the real file.
- **Before enabling the schedule:** a manual end-to-end run on 2 tickers, then a visual check of every dashboard tab.

## 11. Setup the user does themselves

- Get a free Finnhub API key and FRED API key, and put them in `.env` (gitignored).
- Optional: `sudo pmset repeat wakeorpoweron MTWRFSU 23:55:00` to wake the Mac before the midnight run. This is a system setting and isn't changed by the app.
- Load the launchd job (`launchctl load …`) once the manual dry run looks right.

## 12. Later (out of scope for v1)

- Backtesting on the saved point-in-time snapshots, with survivorship-bias-free data.
- A second, AI-only paper portfolio to compare against the approval workflow.
- Paid data (Tiingo/Polygon, earnings-call transcripts) if v1 shows it's worth it.
