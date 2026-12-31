# stock-desk

A local, private research desk. Every night Claude reviews a watchlist and proposes
**paper** trades. You approve or reject each one, and everything is measured against
simply holding SPY. Nothing is hosted and nothing touches a real brokerage account.

The point is to learn, not to make money: does an AI stock picker, or your judgement
on top of it, beat an index fund once costs are counted honestly?

**This is not investment advice.** It's a personal experiment in whether an LLM-driven
process can beat a boring index fund, run entirely on your own machine with your own
API keys.

## What it does

- Picks a watchlist of tickers you choose (up to 25).
- Every night: fetches prices, SEC filings, company news, and macro data; asks Claude
  for one buy/sell/hold call per ticker, with cited evidence and a stated invalidation
  condition; enforces hard rules in code (position caps, no shorting, no leverage, no
  citing sources the job didn't actually fetch).
- You review each proposal the next morning and approve or reject it — nothing trades
  without a human in the loop.
- Approved trades fill at the next market open in a local paper ledger, then get
  scored against SPY over 1-week/1-month/3-month horizons.
- A Streamlit dashboard (bound to `127.0.0.1` only) turns this into a game:
  each AI call is a Yes/No question ("Will NVDA beat SPY?"), your answers earn or lose points once
  the real result is in, and a leaderboard ranks you against backing every AI call. Practice rounds
  use the price history already stored on your Mac. The portfolio has its own page, and
  watchlist, research, screening, holdings, models and the run log are under More.

## Requirements

- Python 3.12 or 3.13.
- The [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) (`claude`), installed and logged in.
  By default (`STOCK_DESK_CLAUDE_RUNNER=cli`) `desk/analyst.py` shells out to `claude -p`
  headlessly (no tools, JSON-only output) for both the per-ticker analysis and the nightly digest.
  Without it, local `nightly.py` will fail at the analysis step. For servers without the CLI,
  set `STOCK_DESK_CLAUDE_RUNNER=xai` and `XAI_API_KEY` (hosted game default) or
  `STOCK_DESK_CLAUDE_RUNNER=api` and `ANTHROPIC_API_KEY`; see `.env.example`.
  - Install: `npm install -g @anthropic-ai/claude-code` (or see the docs above for other options).
  - Authenticate once with `claude login` (or set `ANTHROPIC_API_KEY` — either way the CLI needs to
    be usable non-interactively, which `claude login` leaves it in).
  - If the binary isn't named/located `claude` on your PATH, point `DESK_CLAUDE_BIN` at it.
  - Model names (`sonnet`, `opus`) are set in `desk/config.py`; API model IDs for those aliases
    are `STOCK_DESK_XAI_MODEL` / `STOCK_DESK_XAI_OPUS_MODEL` (xAI) or
    `STOCK_DESK_ANTHROPIC_MODEL` / `STOCK_DESK_ANTHROPIC_OPUS_MODEL` (Anthropic).

### Using Codex, Gemini, or another LLM instead

There's no built-in flag for this — `analyst.py` is written specifically against the Claude
Code CLI's headless output format (`--output-format json`, `--json-schema`, and the
`is_error`/`subtype`/`structured_output` fields it returns). But the analysis and digest
functions both take a `runner` argument (`Runner = Callable[[prompt, schema], str]`,
see `desk/analyst.py`), so swapping backends is a matter of writing your own runner, not
rearchitecting the pipeline:

1. Write a function with the same shape as `run_claude()` in `desk/analyst.py` that shells
   out to your CLI of choice (e.g. `codex exec`, `gemini`) and returns a JSON string shaped
   like `TickerAnalysis` (see the `TickerAnalysis` / evidence / risks fields in that file) —
   or, for the digest, any JSON string with a `result` key.
2. Pass it in: `analyst.analyze_ticker(..., runner=your_runner)` and
   `analyst.write_digest(..., runner=your_digest_runner)` in `nightly.py`, in place of the
   defaults.
3. Keep the same validation contract: a buy/sell needs a non-zero `size_pct` and at least
   one `evidence` item with a real, fetched URL, or the run treats it as a hold. This is
   what keeps the AI's claims checkable regardless of which model produced them.

Different CLIs format structured output differently, so expect to write a small adapter
rather than a one-line swap — `parse_cli_output()` in `desk/analyst.py` shows what Claude
Code's wrapper looks like today and is the thing you'd replace.

## Quick start

### With [uv](https://docs.astral.sh/uv/) (recommended)

```bash
uv sync                                   # installs Python 3.13 and creates .venv automatically
cp .env.example .env                      # then fill in the three values in .env
./run-dashboard.sh                        # open http://127.0.0.1:8501, add tickers on Watchlist
uv run python nightly.py                  # one manual run
uv run python scripts/install_launchd.py  # prints the commands to turn the schedule on (macOS)
```

`uv sync` creates and manages `.venv` for you — there's nothing to set up by hand, and
`uv run` always uses that environment regardless of what's active in your shell.

### Without uv (plain venv + pip)

```bash
python3.13 -m venv .venv                  # 3.12 also works; match pyproject.toml's requires-python
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                   # installs the project + pytest from pyproject.toml
cp .env.example .env                      # then fill in the three values in .env
streamlit run app.py                      # open http://127.0.0.1:8501, add tickers on Watchlist
python nightly.py                         # one manual run
python scripts/install_launchd.py         # prints the commands to turn the schedule on (macOS)
```

Remember to `source .venv/bin/activate` in every new terminal session before running these
commands (or run them via `.venv/bin/python`, `.venv/bin/streamlit`, etc. without activating).

Put your keys in **`.env`**, never in `.env.example`. `.env` is gitignored; `.env.example` is committed.

| Setting | Where to get it |
|---|---|
| `FINNHUB_API_KEY` | free at finnhub.io/register (company news) |
| `FRED_API_KEY` | free at fred.stlouisfed.org (rates, CPI, jobs) |
| `SEC_USER_AGENT` | your name and email, which the SEC asks automated clients to send; sent only to sec.gov |

### Hosted game (Phase 4 preview)

The Vercel-ready Next.js app lives in `web/`. With `DATABASE_URL` unset it uses an in-memory
seeded store so you can build and click through offline. User-facing copy always says **S&P 500**
(never SPY); starting balance is **$10,000**. Deploy notes: `docs/development/hosted-game-deploy.md`.

```bash
cd web && npm install && npm test && npm run build && npm run start
```

## How it works

```
 launchd (12:00am nightly, 10:00am retry)
        │
        ▼
 nightly.py ─ fetch ─► prices · SEC filings · news · macro ─► data/raw/<date>/  (what the AI saw)
        │
        ├─► paper ledger: fill approved trades at the open → mark to market → score old calls vs SPY
        ├─► Claude (one call per ticker, no tools, JSON only)
        ├─► hard rules in code: position cap, no shorting, no leverage, cited sources must be real
        ▼
   data/desk.db  ◄──── app.py (Streamlit, 127.0.0.1 only): reads everything, writes only your decisions
                          └─ Holdings page: reads your brokerage CSV export at view time; never stored or sent
```

- **The nightly job does the work but decides nothing.** Claude suggests trades. Code enforces the rules and rejects any proposal that cites a source the job didn't fetch. If one ticker fails, the others still run, and the 10am retry redoes only the failed tickers.
- **SQLite is the single source of truth.** Positions and cash are derived from the fills (and recorded stock splits), so they can't drift out of sync.
- **Two privacy boundaries.** Claude never sees your real holdings, and the dashboard refuses to run on any address other than your own machine.

| Piece | File(s) |
|---|---|
| Settings (models, limits, paths) | `desk/config.py` |
| Data sources | `desk/fetch/` (prices, edgar, news, macro, bundle) |
| AI step | `desk/analyst.py` — Sonnet per ticker, Opus for the nightly digest |
| Rules, ledger, scorecard | `desk/rules.py`, `desk/portfolio.py`, `desk/scorecard.py` |
| Stock splits | `desk/splits.py` |
| Nightly job / schedule | `nightly.py`, `desk/power.py` (keeps the Mac awake, waits for Wi-Fi), `scripts/install_launchd.py` |
| Dashboard | `app.py`, `desk/ui/` |
| Real holdings (optional, local only) | `desk/holdings.py`, `desk/ui/pages/holdings_page.py` |

## How to use it

**Treat it as a 3-month experiment.**

- **Every morning before market open (about 2 minutes).** Open Play. Answer Yes (approve) or No (reject) on each open call and **always fill in the "Why?" note**, because those notes are the learning data. Approved trades fill at that morning's open. Undecided proposals expire after 2 trading days.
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
| Check last night's run | Run log page (under More), or `tail data/logs/nightly.log data/logs/nightly.err.log` |
| Keep the schedule running (macOS) | Leave the Mac plugged in with the lid open, and run `sudo pmset repeat wakeorpoweron MTWRFSU 23:55:00` once so it wakes before midnight. The job keeps the Mac awake while it runs, but it can't stop the sleep that closing the lid causes |
| Refresh Holdings | Drop a new brokerage positions export (CSV) into the directory set by `DESK_FIDELITY_DIR` (default `~/Documents/Finance/fidelity`) |
| Fund fees on Holdings | Add rows to `data/expense_ratios.csv` (`ticker,expense_ratio_pct`) |
| Claude usage | Roughly one Sonnet call per ticker plus one Opus call per night; trim the watchlist if you hit limits |
| Turn the schedule off (macOS) | `launchctl bootout gui/$(id -u)/com.stockdesk.nightly && rm ~/Library/LaunchAgents/com.stockdesk.nightly.plist` |
| Run tests | `uv run pytest -q` (offline; no API keys needed) |
| Check types | `uv run pyright` |
| Both at once | `make check` |
| Check the latest commit | `make ci` runs the same checks on `HEAD` in a clean temporary worktree, without uncommitted files or `.env` |
| Checks on GitHub | `.github/workflows/checks.yml` runs both on every pull request and every push to `main` |

## Agentic development workflow

Development on the research/prediction dashboard (the part of this project built on top of
`CLAUDE.md`'s Phase 1+ roadmap) uses a small set of specialized Claude Code subagents instead of
one general-purpose session doing everything:

| Agent | Scope |
|---|---|
| `data-engineer` | Price/fundamentals data retrieval, caching, provider integration |
| `financial-analyst` | Financial ratios, company comparison, fundamental scoring |
| `quant-researcher` | Feature engineering, forecasting models, validation, backtesting |
| `frontend-engineer` | Streamlit pages, charts, dashboard UX |
| `qa-reviewer` | Reads the code: formulas, tests, design, security. Never opens the app |
| `dashboard-verifier` | Uses the running dashboard in a browser. Never reads the code |
| `bug-planter` | Hides bugs in throwaway copies, to test `dashboard-verifier` |

Definitions live in `.claude/agents/*.md`; each one states its mission, the project context it
should read first, its responsibilities, what it's *not* allowed to touch, its testing bar, and
the exact shape of the report it hands back.

Cursor reads copies in `.cursor/agents/`. After editing an agent, run
`uv run python -m scripts.sync_cursor_agents` to refresh them. The shared skills live in
`.agents/skills/`, and `.claude/skills/` links to them so Claude Code finds them too. When an agent
in either tool finishes after changing code, `.claude/hooks/verify-on-stop.py` runs `make check`.
`.claude/hooks/ci-before-push.py` stops a Claude Code agent from running `git push` until `make ci`
has passed on the current commit. The Cursor desktop app runs that hook too when it imports Claude
Code settings; Cursor cloud agents don't. Pushes you run yourself in a terminal aren't affected.

### Checking the dashboard in a browser

```
uv run playwright install chromium             # once
uv run python -m scripts.dashboard_check run   # about a minute
```

This opens a throwaway copy of the dashboard filled with made-up data, compares what it shows with
figures worked out separately, and presses the main buttons. It never touches `data/`, `.env`, your
holdings or the internet. `dashboard-verifier` starts from it and then explores by itself. To see whether
that agent still catches bugs, ask Claude to run the `verifier-drill` skill. A drill with four copies takes
about 10 minutes and uses a noticeable share of your Claude usage limit, so don't run it for every change.

The human (or the orchestrating Claude Code session on their behalf) stays in charge of
integration: reviewing each agent's output, running the test suite, resolving conflicts, writing
commits, and keeping `docs/architecture.md`, `docs/data_sources.md`, and
`docs/modeling_methodology.md` in sync with what was actually built. Subagents don't push to
`main` directly or commit on their own — see `CLAUDE.md` for the rules (branching,
Conventional Commits, when to ask before proceeding). `docs/PROJECT_STATUS.md` tracks what's
done, in progress, and next. `docs/decisions/` records the reasoning behind decisions that would
otherwise only live in a chat transcript.

## Known limitations (v1)

- Stock splits, forward and reverse, are handled: share counts, cost basis, portfolio value and call
  scores all account for them, and the trade log keeps what really traded. This relies on Yahoo
  listing the split. If prices jump to a new share basis with no split listed, that ticker's prices are
  ignored for the night and the Run log says so. Fractional shares left by a reverse split are kept, not
  paid out in cash. Details: `docs/decisions/0008-stock-splits.md`.
- Dividends aren't credited, in the paper portfolio or in SPY's side of the comparison.
- Insider trades come from Form 4 filings. One that can't be read, and any past the newest 40 per ticker in
  a night, shows only its date and link. Corrected filings (Form 4/A) aren't included. The SEC uses the
  same codes for open-market and private trades, so the two can't be told apart.
- Free news gives headlines and short summaries, not full articles.
- The scheduled run needs your machine awake until it finishes (about 20 minutes for 20 tickers). If the Mac sleeps
  partway, the tickers it was analyzing can fail. Missed nights show as "Missed" on the Play page.
- The launchd scheduling scripts are macOS-only; on other platforms, run `nightly.py` on your own schedule (e.g. cron).
