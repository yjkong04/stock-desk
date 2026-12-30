# Data Sources

Every source listed here has been evaluated for rate limits, API-key requirements, coverage, and
reliability before being integrated. Nothing is assumed "free and complete" by default.

## Policy (applies to every provider below and any new one)

Before integrating a new provider: investigate its API, rate limits, key requirement, historical
coverage, licensing/permitted usage, and reliability — document the limitations found.

**Data integrity** — every important record retains source, ticker, metric, value, reporting
period, publication/availability date, and retrieval timestamp. Distinguish fiscal-period-end
date from filing date from the date information actually became public — critical for
backtesting; never use information in a historical simulation before it would really have been
available.

**Missing and incorrect data** — never silently fill a missing value with zero or an average;
never fabricate unavailable history; flag stale data and suspicious outliers; handle splits,
dividends, ticker changes, and delistings correctly; communicate incomplete datasets explicitly
rather than hiding the gap.

**Caching** — cache to reduce API load, improve dashboard performance, and respect rate limits,
with expiration tuned per data type (financial statements refresh far less often than live
prices).

## Historical prices

### yfinance (primary)

- **Key required**: no.
- **Rate limit**: none officially published — it's an unofficial wrapper around Yahoo Finance's
  undocumented endpoints, not a stable public API. It has broken before when Yahoo changed the
  endpoint, and could again.
- **Coverage**: broad US-equity daily OHLC history, plus `Adj Close` (dividend/split-adjusted).
- **Used for**: `desk/fetch/prices.py::fetch_yfinance` — open/close (for the paper-trading ledger),
  adjusted close (`adj_close`, for research) and stock splits come from the same call.
- **`Close` is not unadjusted**: even with `auto_adjust=False`, Yahoo restates past open/close prices
  for later splits (only dividends are left out). `desk/splits.py` undoes that before storing. Yahoo can
  also list a split late, or list one without restating prices; see `docs/decisions/0008-stock-splits.md`.
- **Spin-offs**: Yahoo may list a spin-off as an odd-ratio split. The ledger treats it like any split,
  which roughly amounts to reinvesting the spun-off value in the parent.
- **Known limitation**: no SLA; reliability risk is the main reason a fallback exists (below).
  Fundamentals/company-info coverage via `yfinance.Ticker().info` is inconsistent across tickers:
  some fields (sector, industry, market cap, business summary) are frequently missing or absent
  for smaller/foreign-listed tickers, and the endpoint has no documented SLA either.
- **Used for (company profile)**: `desk/fetch/company.py::overview` now calls
  `yfinance.Ticker(ticker).info` on demand for the Research page (name, sector, industry,
  exchange, market cap, business description), to support looking up any US ticker, not just
  watchlist tickers. Any missing or unreadable field is returned as `None` -- never defaulted to
  0, `""`, or a guess -- and the whole call is wrapped so a failure (bad ticker, scraping
  breakage, network error) returns all-`None` fields instead of raising. The UI must treat `None`
  as "not available" and must not render it as if it were a real zero/blank value.

### Stooq (fallback)

- **Key required**: no.
- **Rate limit**: unspecified; used only for tickers yfinance failed to return.
- **Coverage**: daily OHLC via CSV download; **no adjusted-close column** — `adj_close` is always
  `NULL` for Stooq-sourced rows (see `docs/decisions/0002-adjusted-close-schema.md`).
- **Splits**: prices are split-adjusted, but the split itself isn't reported. Splits already known from
  Yahoo are undone; an unknown one is caught by comparing with stored prices.
- **Used for**: `desk/fetch/prices.py::fetch_stooq`, only as a per-ticker fallback when yfinance
  doesn't return that ticker.

### Evaluated but not integrated

| Provider | Why not (yet) |
|---|---|
| Tiingo | Real documented API, generous free tier (50 req/hour), clean adjusted-close history. Good candidate if yfinance's reliability becomes a real problem — needs a free API key, so introducing it is a decision for the user, not something to add silently. |
| Alpha Vantage | Free tier recently tightened to 25 requests/**day** — too restrictive for iterative dashboard use. |
| Financial Modeling Prep | Good fundamentals/ratio coverage, but meaningful free-tier limits (250 req/day) and paid tiers for real use — a Phase 2 (fundamentals) decision, not Phase 1. |
| Polygon.io | Free tier is end-of-day delayed data only, 5 calls/min — thin for this project's needs. |

## Company filings / fundamentals

### SEC EDGAR

- **Key required**: requires a `SEC_USER_AGENT` string identifying the requester (SEC policy, not
  a paid key).
- **Coverage**: 10-K/10-Q filings, insider (Form 4) filings, company facts.
- **Used for**: `desk/fetch/edgar.py` — currently only for the paper-trading analyst's per-ticker
  context, not yet parsed into structured fundamentals/ratios.
- **Rate limit**: 10 requests/second
  ([SEC policy](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)).
  `Edgar` spaces its requests 0.2s apart, and stops reading a ticker's Form 4s if the SEC answers 403 or 429.
- **Insider trades**: `desk/fetch/form4.py` parses each Form 4's XML into insider name and role plus, per
  transaction, date, code, shares, price and shares held after. `category` (our grouping of the
  [SEC codes](https://www.sec.gov/edgar/searchedgar/ownershipformcodes.html)) and `value` (shares × price)
  are calculated; the rest is as reported, and missing numbers stay `None`. Unreadable filings keep
  their date and link with `amounts_parsed: false`. Form 4/A amendments aren't fetched.
- **Known limitation**: amounts in 10-K/10-Q/8-K filing text are currently unparsed; treated as
  text context for the LLM, not as structured numeric data yet.
- **Authoritative for**: reported US company financial figures, per `CLAUDE.md` §4 — prefer this
  over any third-party aggregator once fundamentals/ratios work (Phase 2) begins.

### Universe fundamentals refresh — real timing check (2026-12-03)

Ran `universe_refresh.run_fundamentals` against a real 50-ticker subset of
`data/universe/sp500_constituents.csv` (the first 50 rows, `/tmp/sp500_subset_50.csv`), against
a throwaway database (`DESK_DATA_DIR=/tmp/universe_timing_check/data`), using the real
`SEC_USER_AGENT` from this repo's `.env`, with `UNIVERSE_EDGAR_CALLS_PER_SECOND=2.0` and
`UNIVERSE_YFINANCE_CALLS_PER_SECOND=1.0` (the defaults in `desk/config.py`) and
`universe_refresh.default_deps()` (real `Edgar` and `desk.fetch.company.overview`, not fakes).

Result: `ok` in `50.8` seconds for 50 tickers (`1.02` seconds/ticker). All 50 tickers in the
subset (including `GOOG`/`GOOGL` dual-class shares) completed with status `ok` and no EDGAR
coverage gaps or yfinance failures — `universe_run_tickers` shows zero `failed` rows for this
run. Extrapolating linearly to the full ~503-ticker list: `~503 * 1.02s ≈ 513s ≈ 8.6 minutes`.

This **revises the spec's original 15–20 minute estimate downward** — a full run is roughly
8–9 minutes, not 15–20, under real network conditions on 2026-12-03. The per-ticker time
(~1.02s) lines up almost exactly with the `UNIVERSE_YFINANCE_CALLS_PER_SECOND=1.0` floor (one
yfinance call per ticker, minimum 1.0s apart) — i.e. the yfinance rate limit, not EDGAR's or
actual network latency, is the binding constraint for this run. The EDGAR limiter
(`UNIVERSE_EDGAR_CALLS_PER_SECOND=2.0`) never visibly added wait time here, since each EDGAR
call's own round-trip latency was apparently already close to or above its 0.5s floor.

Because the result is comfortably faster than planned for, there is no correctness or
reliability reason to loosen the current rate limits — they are not causing a problem. If
faster full runs become desirable, `UNIVERSE_YFINANCE_CALLS_PER_SECOND` is the one to raise
first (it is the observed bottleneck), but doing so is a tuning decision for the orchestrator/
user, not something this check changes on its own. No tickers failed in this run, so this check
did not surface any EDGAR coverage gaps to document — that risk (e.g. ADRs or non-equity
tickers with no SEC filer) remains real for the full 503-ticker list and should be watched on
the first full run.

## Screening universe (Phase 4, Sub-project A)

- **Candidate list**: `data/universe/sp500_constituents.csv`, a bundled, user-editable snapshot
  of S&P 500 constituents (sourced once from Wikipedia's "List of S&P 500 companies"; see that
  file's commit history for the snapshot date). Replacing this file changes what gets screened —
  it is not fetched live.
- **Refresh cadence**: price-based signals daily (`universe_refresh.py --kind price`),
  fundamentals + market cap weekly (`universe_refresh.py --kind fundamentals`) — split because
  fundamentals only change quarterly at most while price signals change daily, and fundamentals
  are the expensive, one-request-per-ticker call.
- **Rate limiting**: `desk/fetch/throttle.py`, defaults in `desk/config.py`
  (`UNIVERSE_EDGAR_CALLS_PER_SECOND`, `UNIVERSE_YFINANCE_CALLS_PER_SECOND`) — see the real timing
  check above for why the current defaults are not a bottleneck worth loosening yet.
- **Scheduling**: `scripts/install_launchd.py` writes (but does not activate)
  `com.stockdesk.universe-price` and `com.stockdesk.universe-fundamentals` launchd jobs, mirroring
  the existing nightly job's opt-in activation step.
- **Run tracking**: `universe_runs`/`universe_run_tickers` — dedicated tables, kept separate from
  the existing `runs`/`run_tickers` (which have a `CHECK` constraint on `kind` and several other
  tables' foreign keys into them) rather than widened to cover this. These do not currently
  appear on the Run Log page.
- **`status='ok'` does not mean every field succeeded.** `universe_run_tickers.status='ok'` for a
  `fundamentals` run means EDGAR fundamentals were fetched successfully — it does not guarantee
  `market_cap` (a separate, independently-failing yfinance call) also succeeded. When it doesn't,
  that ticker's row still gets an `error` note (e.g. `"market_cap unavailable (yfinance) --
  price_to_sales not computed"`) even though `status` stays `'ok'`, since the EDGAR-derived
  ratios are genuinely usable. Check `error`, not just `status`, before assuming full coverage for
  a ticker.
- **Outdated filings are left out.** A figure needs every SEC input to be from a period that ended within
  240 days (`valuation.MAX_FACT_AGE_DAYS`). Companies change SEC tags, and then a series just stops: before
  this limit, Screening showed JPMorgan's 2014 growth as current. The limit isn't shorter because companies
  file no separate fourth quarter, so in early May the newest quarter can be September's. The cost, on
  2026-12-30: cash-to-debt fell from 430 companies to 268 (76 of the 162 lost had debt from before 2025), and
  20 companies, such as Citigroup and Duke Energy, have no ratios because the SEC's data for them ends by March.
- **Research follows the same limit** for its ratios, its score and the peers it compares with. The filings
  themselves stay on the page with their dates, and a note names what was left out. A score built on fewer
  categories isn't a better one: on 2026-12-30, of the 18 S&P 500 scores that moved by 10 points or more, 14 rose,
  10 of them because every figure behind their financial health category was dropped.
- **Backup XBRL tags** (`edgar.BACKUP_FACT_TAGS`) fill only the periods that the main tags don't cover.
  Beyond revenue, this covers abandoned equity (`StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest`),
  capex (`PaymentsToAcquireProductiveAssets`), cash (`CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents`; the cash-equivalents-only tag is left out because it omits cash), long-term debt
  (capital-lease obligation tags), and net income (`ProfitLoss`).
- **Ratio `as_of` is the oldest SEC input date** among that ratio's inputs. A fresh debt date cannot hide
  stale cash behind a newer stamp; if any input is older than 240 days, the ratio is omitted.
- **Dotted share-class tickers** (`BRK.B`, `BF.B`) are normalized to the SEC/Yahoo dashed form (`BRK-B`,
  `BF-B`) for universe refresh and EDGAR CIK lookup. A candidate saved under the dotted spelling moves to the
  dashed one, with its cached metrics, on the next refresh. `AES` and `TECH` are missing from the SEC's
  `company_tickers.json` despite live filings; `edgar.TICKER_CIK_OVERRIDES` maps them from submissions.
- **Cached company profiles** (`sector`, `issuer_id`, `market_cap` on `universe_candidates`) feed the hosted
  game's slate. When a refresh can't get one of them, the cached value stays, `profile_updated_at` keeps its
  earlier time, and the ticker's run note names what was kept. A market cap that isn't a finite number above zero counts as missing, cached or fresh. Ratios still use only the fresh market cap.
- **Successor registrants** (e.g. XOM CIK `2115436`) fall back to a known predecessor (`PREDECESSOR_CIKS`)
  when the successor cannot support a trailing twelve-month total.
- **Nightly analyst bundle** applies the same 240-day filter and labels each fundamental with `period_type`
  / `as_of`. Every action, hold included, has its evidence URLs verified and its dollar/percent figures checked against
  the fetched data and the portfolio weights in the prompt. Figures match by size, so "down 5%" matches -0.05;
  the check doesn't judge whether the direction is right.

## News

### Finnhub

- **Key required**: yes (`FINNHUB_API_KEY`).
- **Used for**: `desk/fetch/news.py`, company news for the paper-trading analyst.

## Macro data

### FRED (Federal Reserve Economic Data)

- **Key required**: yes (`FRED_API_KEY`).
- **Series currently pulled**: `DGS10` (10-year Treasury), `CPIAUCSL` (CPI), `UNRATE`
  (unemployment), `FEDFUNDS` (fed funds rate) — see `desk/config.py::FRED_SERIES`.
- **Used for**: `desk/fetch/macro.py`, nightly macro context for the paper-trading digest.

## Data integrity notes

- Every price row keeps its `source` (`"yfinance"` / `"stooq"` / `"test"`), so it's always
  possible to tell where a number came from.
- Never backfill a missing `adj_close` or any other field with 0 or an interpolated guess —
  leave it `NULL` and let the consuming code decide how to handle that explicitly.
- When fundamentals/ratios work begins (Phase 2), it must track fiscal-period-end date, filing
  date, and retrieval date separately (`CLAUDE.md` §4) — this is not yet implemented because
  fundamentals aren't stored yet at all.
