# Data Sources

Per `CLAUDE.md` §4: every source listed here has been evaluated for rate limits, API-key
requirements, coverage, and reliability before being integrated. Nothing is assumed "free and
complete" by default.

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
