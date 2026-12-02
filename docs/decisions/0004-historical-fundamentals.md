# 0004 — Parse historical (not just latest) fundamentals from SEC EDGAR

**Status**: Proposed.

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

Extend `Edgar.fundamentals()` (or add a parallel method, naming TBD during implementation) to
return the full history of periodic values per tag, not just the latest one, while preserving
the existing single-latest-value behavior for any current caller that depends on it (the nightly
analyst bundle, `desk/fetch/bundle.py`). The exact shape is an implementation decision, not a
pre-committed one — likely a `history()` method returning `{metric: [{"value", "period_end",
"form", "start"}, ...]}` sorted chronologically, reusing the same `FACT_TAGS` mapping and
periodic-vs-instant/quarter-vs-YTD disambiguation logic (`_fact_key`) already proven correct for
the latest-value case.

## Scope of this change

- `desk/fetch/edgar.py`: historical parsing, same data source, no new provider.
- `desk/ui/pages/research_page.py`: a trend chart (or small multi-point display) per fundamentals
  metric in the Fundamentals section, reusing `desk/ui/charts.py`'s existing styling.
- Possibly `desk/valuation.py`: once multi-period history exists, a trailing growth rate (e.g.
  YoY revenue growth) becomes computable — left as a follow-up decision once the data layer
  lands, not committed here.

## Explicitly out of scope

- No new data provider.
- No change to the nightly batch job's existing latest-value usage in `desk/fetch/bundle.py`
  unless a real need for history there emerges.
- No valuation ratio changes beyond what's listed above as a possible follow-up.

## Consequences

- SEC's `companyfacts` payload is larger per request than what's currently parsed out of it, but
  no additional HTTP requests are needed — the full history is already being downloaded and
  partially discarded today.
- `_fact_key`'s existing periodic/instant and quarter-vs-year-to-date tie-breaking logic needs to
  generalize from "pick the single best" to "keep all periodic facts, still disambiguating
  quarter vs. YTD duplicates for the same `end` date" — this is the main correctness risk in the
  implementation and will need its own test coverage distinct from the existing latest-value
  tests.
