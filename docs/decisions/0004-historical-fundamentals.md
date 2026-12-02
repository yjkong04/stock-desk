# 0004 — Parse historical (not just latest) fundamentals from SEC EDGAR

**Status**: Accepted and implemented.

## Context

`Edgar.fundamentals(ticker)` (`desk/fetch/edgar.py`) already fetches SEC's `companyfacts` XBRL
endpoint, which contains every historical reported value for each fact tag (e.g. every quarterly
and annual `Revenues` figure a company has ever filed), but the current implementation keeps only
the single newest value per metric and discards the rest. `CLAUDE.md` §3B requires showing
historical trends ("show historical trends rather than relying exclusively on the latest
financial snapshot"), and the Research page's Fundamentals section (added in
`feat(ui): add Research page for any US-listed ticker`) currently only has one data point per
metric to show — a trend chart isn't possible yet.

## Decision

Added `Edgar.history(ticker) -> dict[str, list[dict]]`, returning every reported periodic value
per metric oldest-to-newest. `Edgar.fundamentals()` is now a thin view over `history()` (its
latest entry per metric), so both share one source of truth — the existing latest-value tests
pass unchanged, confirming the refactor is behavior-preserving. `_fact_key`'s quarter-vs-YTD and
cross-tag disambiguation generalizes from "pick the single best across the whole series" to
"dedupe per `period_end`, keep every distinct period" (`commit b9455a6`).

The Research page's Fundamentals section gained a trend chart with a metric picker
(`desk/ui/charts.py::fundamentals_trend_chart`, `commit fb2bf51`), and a new "Growth" category
of YoY growth rates (`desk/valuation.py::compute_growth_rates`, `commit 233250a`) — the latter
was originally scoped as a follow-up decision but folded into this same change per request rather
than deferred to a separate PR.

## Scope of this change

- `desk/fetch/edgar.py`: historical parsing (`history()`), same data source, no new provider.
- `desk/ui/pages/research_page.py`: a trend chart per fundamentals metric in the Fundamentals
  section, reusing `desk/ui/charts.py`'s existing styling; a new Growth ratio category in the
  Valuation & financial health section.
- `desk/valuation.py`: `compute_growth_rates()` — YoY revenue/net-income growth, computed only
  when a reported period falls close enough (within 45 days) to one year before the latest one;
  never fabricates a comparison otherwise.

## Explicitly out of scope

- No new data provider.
- No change to the nightly batch job's existing latest-value usage in `desk/fetch/bundle.py`
  (it still calls `fundamentals()`, unaffected by the refactor).
- No further valuation ratio changes beyond YoY revenue/net-income growth.

## Consequences

- SEC's `companyfacts` payload is larger per request than what's currently parsed out of it, but
  no additional HTTP requests are needed — the full history is already being downloaded and
  partially discarded today.
- `_fact_key`'s existing periodic/instant and quarter-vs-year-to-date tie-breaking logic needs to
  generalize from "pick the single best" to "keep all periodic facts, still disambiguating
  quarter vs. YTD duplicates for the same `end` date" — this is the main correctness risk in the
  implementation and will need its own test coverage distinct from the existing latest-value
  tests.
