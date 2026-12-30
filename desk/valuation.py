"""Valuation and fundamental ratio calculations.

Computes only the ratios whose required inputs are actually present and
usable (non-None, non-zero denominators). Per CLAUDE.md section 4, a missing
input is never silently filled with zero or an average -- the ratio simply
does not appear in the output dict.

Inputs come from two sources, SEC filings and Yahoo Finance:
- `fundamentals`: the dict returned by desk.fetch.edgar.Edgar.fundamentals(),
  keyed by revenue/net_income/operating_cash_flow/cash/long_term_debt/
  total_assets/total_liabilities/stockholders_equity/capital_expenditures,
  each a {"value", "period_end", "form", "tag", "start"} dict (any key may
  be absent).
- `trailing_year`: the dict returned by desk.fetch.edgar.trailing_year(), the same shape.
- `market_cap`: a float from the company overview, or None if unavailable.

Each computed ratio also carries its `category` (matching CLAUDE.md section
3B's growth/profitability/financial_health/valuation groupings), a display
`label`, the `as_of` period_end of the fundamentals fact it was computed
from, and the list of `inputs` (fundamentals keys and/or "market_cap") used,
for traceability back to the raw reported figures.
"""
from __future__ import annotations

from datetime import date, timedelta

YOY_TOLERANCE_DAYS = 45
# Companies don't file a fourth quarter on its own, so until the first quarter's report in mid-May the newest
# quarter can be September's, about 230 days back. Anything older isn't current.
MAX_FACT_AGE_DAYS = 240
_GROWTH_METRICS = {"revenue": "Revenue growth (YoY)", "net_income": "Net income growth (YoY)"}


def recent(history: dict[str, list[dict]], today: date) -> dict[str, list[dict]]:
    """`history` without the metrics whose newest period ended over MAX_FACT_AGE_DAYS ago. When a company
    changes its SEC tag, a series can stop years back, and its last value would pass for today's.

    Older periods inside a still-fresh series are kept: year-over-year growth needs the prior-year
    comparison, which is intentionally older than the 240-day cutoff."""
    oldest = (today - timedelta(days=MAX_FACT_AGE_DAYS)).isoformat()
    return {name: periods for name, periods in history.items() if periods and periods[-1]["period_end"] >= oldest}


def fact_is_fresh(fact: dict | None, today: date) -> bool:
    """True when `fact` has a period_end within MAX_FACT_AGE_DAYS of `today`."""
    if not isinstance(fact, dict):
        return False
    period_end = fact.get("period_end")
    if not isinstance(period_end, str):
        return False
    oldest = (today - timedelta(days=MAX_FACT_AGE_DAYS)).isoformat()
    return period_end >= oldest


def latest_fresh(history: dict[str, list[dict]], today: date) -> dict[str, dict]:
    """The newest fact per metric, only for metrics whose newest period is within the age limit.
    Used by the nightly analyst bundle so the LLM never sees abandoned-tag figures."""
    return {name: periods[-1] for name, periods in recent(history, today).items()}


def _nearest_period(periods: list[dict], target: date, tolerance_days: int = YOY_TOLERANCE_DAYS) -> dict | None:
    """The period whose period_end falls closest to `target`, within `tolerance_days` -- or None
    if nothing in `periods` is close enough. Guards against matching the wrong fiscal quarter
    when periods aren't exactly a year apart (irregular filing cadences, fiscal year changes)."""
    best, best_diff = None, None
    for p in periods:
        try:
            end = date.fromisoformat(p["period_end"])
        except (KeyError, ValueError, TypeError):
            continue
        diff = abs((end - target).days)
        if diff <= tolerance_days and (best_diff is None or diff < best_diff):
            best, best_diff = p, diff
    return best


def compute_growth_rates(history: dict[str, list[dict]]) -> dict[str, dict]:
    """Year-over-year growth for metrics with a reported period close to one year before the
    latest one (within YOY_TOLERANCE_DAYS). Growth off a negative prior-period base divides by
    the base's absolute value so the sign still reflects improvement vs. deterioration (e.g.
    net income moving from -100 to -50 is +50%, not -50%). Never fabricates a comparison when no
    sufficiently-close prior-year period exists -- the metric is simply absent from the result."""
    result: dict[str, dict] = {}
    for key, label in _GROWTH_METRICS.items():
        periods = history.get(key)
        if not periods or len(periods) < 2:
            continue
        latest = periods[-1]
        try:
            latest_end = date.fromisoformat(latest["period_end"])
        except (KeyError, ValueError, TypeError):
            continue
        prior = _nearest_period(periods[:-1], latest_end - timedelta(days=365))
        if prior is None:
            continue
        prior_value, latest_value = prior.get("value"), latest.get("value")
        if not isinstance(prior_value, (int, float)) or isinstance(prior_value, bool) or prior_value == 0:
            continue
        if not isinstance(latest_value, (int, float)) or isinstance(latest_value, bool):
            continue
        result[f"{key}_yoy_growth"] = {
            "value": round((latest_value - prior_value) / abs(prior_value), 4),
            "label": label,
            "category": "growth",
            "as_of": latest["period_end"],
            "inputs": [key],
        }
    return result


def _fact_value(fundamentals: dict, key: str) -> float | None:
    """Return the numeric value for a fundamentals key, or None if the key
    is absent or its value isn't a real number."""
    f = fundamentals.get(key)
    if not isinstance(f, dict):
        return None
    value = f.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _period_end(fundamentals: dict, key: str) -> str | None:
    f = fundamentals.get(key)
    return f.get("period_end") if isinstance(f, dict) else None


def _start(fundamentals: dict, key: str) -> str | None:
    f = fundamentals.get(key)
    return f.get("start") if isinstance(f, dict) else None


def _as_of(*period_ends: str | None) -> str | None:
    """Stamp a ratio with the oldest of its SEC input dates. A fresh debt date must not hide
    stale cash (or any other older input) behind a newer as_of."""
    dates = [d for d in period_ends if isinstance(d, str)]
    return min(dates) if dates else None


def _inputs_fresh(today: date | None, *facts: dict | None) -> bool:
    """When `today` is set, every provided fact must fall inside the age limit. Missing facts are
    the caller's problem (the ratio path already requires them); this only rejects stale ones."""
    if today is None:
        return True
    return all(fact_is_fresh(f, today) for f in facts if f is not None)


def compute_ratios(fundamentals: dict, trailing_year: dict, market_cap: float | None,
                   today: date | None = None) -> dict[str, dict]:
    """`fundamentals` holds each metric's latest reported figure, often a single quarter.
    `trailing_year` (edgar.trailing_year) holds the last 12 months of revenue, profit and cash flow.
    Price multiples need the full year: dividing by one quarter makes a stock look about four times as
    expensive as it is, and desk/scoring.py's thresholds assume annual figures.

    Compute whichever valuation/profitability/financial-health ratios are
    supported by the given inputs. Ratios whose required inputs are missing
    or whose denominator is zero/None are simply absent from the result.

    `as_of` is always the oldest SEC input date among the ratio's inputs, so a mixed-date pair
    (e.g. 2019 cash with 2026 debt) cannot be stamped with only the newer date. When `today` is
    given, any ratio with a stale (> MAX_FACT_AGE_DAYS) SEC input is omitted entirely."""
    result: dict[str, dict] = {}

    revenue = _fact_value(fundamentals, "revenue")
    net_income = _fact_value(fundamentals, "net_income")
    cash = _fact_value(fundamentals, "cash")
    long_term_debt = _fact_value(fundamentals, "long_term_debt")
    total_assets = _fact_value(fundamentals, "total_assets")
    total_liabilities = _fact_value(fundamentals, "total_liabilities")

    revenue_year = _fact_value(trailing_year, "revenue")
    net_income_year = _fact_value(trailing_year, "net_income")
    cash_flow_year = _fact_value(trailing_year, "operating_cash_flow")
    capex_year = _fact_value(trailing_year, "capital_expenditures")

    # Price/Sales needs a usable market cap and positive revenue.
    if (market_cap is not None and market_cap > 0 and revenue_year is not None and revenue_year > 0
            and _inputs_fresh(today, trailing_year.get("revenue"))):
        result["price_to_sales"] = {
            "value": round(market_cap / revenue_year, 4),
            "label": "Price/Sales",
            "category": "valuation",
            "as_of": _as_of(_period_end(trailing_year, "revenue")),
            "inputs": ["market_cap", "revenue"],
        }

    # Net margin: net_income can legitimately be negative (a real loss), so
    # the denominator (revenue) is guarded against zero/missing. Both facts
    # must also cover the same reporting window -- a 10-Q can report revenue
    # for one span and net income for another (e.g. quarter vs. year-to-date),
    # and dividing across mismatched periods produces a meaningless number.
    # Only compute when revenue and net_income share the same start and
    # period_end; never guess or fabricate an aligned value.
    if (revenue is not None and revenue > 0 and net_income is not None
            and _period_end(fundamentals, "revenue") == _period_end(fundamentals, "net_income")
            and _start(fundamentals, "revenue") == _start(fundamentals, "net_income")
            and _inputs_fresh(today, fundamentals.get("revenue"), fundamentals.get("net_income"))):
        result["net_margin"] = {
            "value": round(net_income / revenue, 4),
            "label": "Net margin",
            "category": "profitability",
            "as_of": _as_of(_period_end(fundamentals, "revenue"), _period_end(fundamentals, "net_income")),
            "inputs": ["net_income", "revenue"],
        }

    # Operating cash flow margin: same guard, operating_cash_flow may be negative. Over 12 months, because a
    # 10-Q gives cash flow for the year to date but revenue for the quarter, which can't be divided.
    if (revenue_year is not None and revenue_year > 0 and cash_flow_year is not None
            and _period_end(trailing_year, "operating_cash_flow") == _period_end(trailing_year, "revenue")
            and _inputs_fresh(today, trailing_year.get("operating_cash_flow"), trailing_year.get("revenue"))):
        result["operating_cash_flow_margin"] = {
            "value": round(cash_flow_year / revenue_year, 4),
            "label": "Operating cash flow margin",
            "category": "profitability",
            "as_of": _as_of(_period_end(trailing_year, "operating_cash_flow"),
                            _period_end(trailing_year, "revenue")),
            "inputs": ["operating_cash_flow", "revenue"],
        }

    # Cash-to-debt: if long_term_debt is present but exactly 0, the company
    # has no long-term debt and the ratio doesn't meaningfully apply (and
    # would divide by zero), so it's skipped rather than reported as infinite.
    if (cash is not None and long_term_debt is not None and long_term_debt > 0
            and _inputs_fresh(today, fundamentals.get("cash"), fundamentals.get("long_term_debt"))):
        result["cash_to_debt"] = {
            "value": round(cash / long_term_debt, 4),
            "label": "Cash-to-debt",
            "category": "financial_health",
            "as_of": _as_of(_period_end(fundamentals, "cash"), _period_end(fundamentals, "long_term_debt")),
            "inputs": ["cash", "long_term_debt"],
        }

    # Liabilities/assets needs positive total assets as the denominator.
    if (total_liabilities is not None and total_assets is not None and total_assets > 0
            and _inputs_fresh(today, fundamentals.get("total_liabilities"), fundamentals.get("total_assets"))):
        result["liabilities_to_assets"] = {
            "value": round(total_liabilities / total_assets, 4),
            "label": "Liabilities/assets",
            "category": "financial_health",
            "as_of": _as_of(_period_end(fundamentals, "total_liabilities"),
                            _period_end(fundamentals, "total_assets")),
            "inputs": ["total_liabilities", "total_assets"],
        }

    stockholders_equity = _fact_value(fundamentals, "stockholders_equity")

    # P/E = market_cap / net_income directly, per docs/decisions/0007 -- market_cap already
    # encodes price x shares, so this is algebraically equivalent to (price per share) / EPS
    # without needing shares outstanding as an intermediate (and without fetching the dei
    # namespace that would require). A loss-making company (net_income <= 0) has no meaningful
    # P/E, so it's skipped rather than shown as negative or near-infinite.
    if (market_cap is not None and market_cap > 0 and net_income_year is not None and net_income_year > 0
            and _inputs_fresh(today, trailing_year.get("net_income"))):
        result["price_to_earnings"] = {
            "value": round(market_cap / net_income_year, 4),
            "label": "Price/Earnings",
            "category": "valuation",
            "as_of": _as_of(_period_end(trailing_year, "net_income")),
            "inputs": ["market_cap", "net_income"],
        }

    # P/B needs positive reported stockholders' equity.
    if (market_cap is not None and market_cap > 0 and stockholders_equity is not None and stockholders_equity > 0
            and _inputs_fresh(today, fundamentals.get("stockholders_equity"))):
        result["price_to_book"] = {
            "value": round(market_cap / stockholders_equity, 4),
            "label": "Price/Book",
            "category": "valuation",
            "as_of": _as_of(_period_end(fundamentals, "stockholders_equity")),
            "inputs": ["market_cap", "stockholders_equity"],
        }

    # P/FCF: free cash flow = operating cash flow - capex. Only meaningful when positive --
    # a company burning cash has no meaningful "price per dollar of free cash flow."
    if (market_cap is not None and market_cap > 0 and cash_flow_year is not None and capex_year is not None
            and _period_end(trailing_year, "operating_cash_flow")
            == _period_end(trailing_year, "capital_expenditures")
            and _inputs_fresh(today, trailing_year.get("operating_cash_flow"),
                              trailing_year.get("capital_expenditures"))):
        free_cash_flow = cash_flow_year - capex_year
        if free_cash_flow > 0:
            result["price_to_free_cash_flow"] = {
                "value": round(market_cap / free_cash_flow, 4),
                "label": "Price/Free cash flow",
                "category": "valuation",
                "as_of": _as_of(_period_end(trailing_year, "operating_cash_flow"),
                                _period_end(trailing_year, "capital_expenditures")),
                "inputs": ["market_cap", "operating_cash_flow", "capital_expenditures"],
            }

    return result


def missing_ratio_reasons() -> dict[str, str]:
    """Textbook ratios from CLAUDE.md section 3B's Valuation list that this codebase still
    cannot compute, and why -- surfaced to the UI per CLAUDE.md sections 8 and 10 so the gap is
    explained rather than hidden. P/E, P/B, and P/FCF were unlocked by
    docs/decisions/0007-expanded-fundamentals-coverage.md and are no longer listed here."""
    return {
        "forward_price_to_earnings": (
            "Needs analyst forward-earnings estimates, which no integrated "
            "data source currently provides."
        ),
        "ev_to_ebitda": (
            "Needs enterprise value (market cap + total debt - cash, where "
            "total debt should include short-term debt we don't fetch) and "
            "EBITDA (operating income plus depreciation and amortization, "
            "neither of which is fetched) -- not currently computable."
        ),
    }
