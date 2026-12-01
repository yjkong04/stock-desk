"""Valuation and fundamental ratio calculations.

Computes only the ratios whose required inputs are actually present and
usable (non-None, non-zero denominators). Per CLAUDE.md section 4, a missing
input is never silently filled with zero or an average -- the ratio simply
does not appear in the output dict.

Inputs come from two independently-sourced places:
- `fundamentals`: the dict returned by desk.fetch.edgar.Edgar.fundamentals(),
  keyed by revenue/net_income/operating_cash_flow/cash/long_term_debt/
  total_assets/total_liabilities, each a {"value", "period_end", "form",
  "tag", "start"} dict (any key may be absent).
- `market_cap`: a float from the company overview, or None if unavailable.

Each computed ratio also carries its `category` (matching CLAUDE.md section
3B's growth/profitability/financial_health/valuation groupings), a display
`label`, the `as_of` period_end of the fundamentals fact it was computed
from, and the list of `inputs` (fundamentals keys and/or "market_cap") used,
for traceability back to the raw reported figures.
"""
from __future__ import annotations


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


def compute_ratios(fundamentals: dict, market_cap: float | None) -> dict[str, dict]:
    """Compute whichever valuation/profitability/financial-health ratios are
    supported by the given inputs. Ratios whose required inputs are missing
    or whose denominator is zero/None are simply absent from the result."""
    result: dict[str, dict] = {}

    revenue = _fact_value(fundamentals, "revenue")
    net_income = _fact_value(fundamentals, "net_income")
    operating_cash_flow = _fact_value(fundamentals, "operating_cash_flow")
    cash = _fact_value(fundamentals, "cash")
    long_term_debt = _fact_value(fundamentals, "long_term_debt")
    total_assets = _fact_value(fundamentals, "total_assets")
    total_liabilities = _fact_value(fundamentals, "total_liabilities")

    # Price/Sales needs a usable market cap and positive revenue.
    if market_cap is not None and market_cap > 0 and revenue is not None and revenue > 0:
        result["price_to_sales"] = {
            "value": round(market_cap / revenue, 4),
            "label": "Price/Sales",
            "category": "valuation",
            "as_of": _period_end(fundamentals, "revenue"),
            "inputs": ["market_cap", "revenue"],
        }

    # Net margin: net_income can legitimately be negative (a real loss), so
    # only the denominator (revenue) is guarded against zero/missing.
    if revenue is not None and revenue > 0 and net_income is not None:
        result["net_margin"] = {
            "value": round(net_income / revenue, 4),
            "label": "Net margin",
            "category": "profitability",
            "as_of": _period_end(fundamentals, "revenue"),
            "inputs": ["net_income", "revenue"],
        }

    # Operating cash flow margin: same guard, operating_cash_flow may be negative.
    if revenue is not None and revenue > 0 and operating_cash_flow is not None:
        result["operating_cash_flow_margin"] = {
            "value": round(operating_cash_flow / revenue, 4),
            "label": "Operating cash flow margin",
            "category": "profitability",
            "as_of": _period_end(fundamentals, "revenue"),
            "inputs": ["operating_cash_flow", "revenue"],
        }

    # Cash-to-debt: if long_term_debt is present but exactly 0, the company
    # has no long-term debt and the ratio doesn't meaningfully apply (and
    # would divide by zero), so it's skipped rather than reported as infinite.
    if cash is not None and long_term_debt is not None and long_term_debt > 0:
        result["cash_to_debt"] = {
            "value": round(cash / long_term_debt, 4),
            "label": "Cash-to-debt",
            "category": "financial_health",
            "as_of": _period_end(fundamentals, "long_term_debt"),
            "inputs": ["cash", "long_term_debt"],
        }

    # Liabilities/assets needs positive total assets as the denominator.
    if total_liabilities is not None and total_assets is not None and total_assets > 0:
        result["liabilities_to_assets"] = {
            "value": round(total_liabilities / total_assets, 4),
            "label": "Liabilities/assets",
            "category": "financial_health",
            "as_of": _period_end(fundamentals, "total_assets"),
            "inputs": ["total_liabilities", "total_assets"],
        }

    return result


def missing_ratio_reasons() -> dict[str, str]:
    """Textbook ratios from CLAUDE.md section 3B's Valuation list that this
    codebase cannot currently compute, and why -- surfaced to the UI per
    CLAUDE.md sections 8 and 10 so the gap is explained rather than hidden."""
    return {
        "price_to_earnings": (
            "Needs EPS or shares outstanding to turn net income into a "
            "per-share figure (or market_cap / net_income directly) -- "
            "shares outstanding is not currently fetched from any data source."
        ),
        "forward_price_to_earnings": (
            "Needs analyst forward-earnings estimates, which no integrated "
            "data source currently provides."
        ),
        "price_to_book": (
            "Needs shareholders' equity (total_assets minus total_liabilities "
            "is a rough proxy, but a dedicated StockholdersEquity fact isn't "
            "fetched) and shares outstanding or market_cap paired with equity; "
            "not currently available."
        ),
        "ev_to_ebitda": (
            "Needs enterprise value (market cap + total debt - cash, where "
            "total debt should include short-term debt we don't fetch) and "
            "EBITDA (operating income plus depreciation and amortization, "
            "neither of which is fetched) -- not currently computable."
        ),
        "price_to_free_cash_flow": (
            "Needs free cash flow (operating cash flow minus capital "
            "expenditures). Capital expenditures are not currently fetched "
            "from any data source, so free cash flow -- and this ratio -- "
            "cannot be computed."
        ),
    }
