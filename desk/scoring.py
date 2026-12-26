"""Composite investment-quality scoring (CLAUDE.md section 6, docs/decisions/0005).

Pure math over plain dicts/lists/floats -- no network calls, no Streamlit, no
database access. Callers (the Research page) are responsible for extracting
`company_metrics` and `peer_metrics_by_ticker` from fetched data; this module
only turns numbers already in hand into 0-100 scores and a weighted
composite.

Two normalization strategies, chosen per-metric at scoring time:

1. Sector-relative percentile rank (`percentile_score`) when at least
   `MIN_SECTOR_PEERS` same-sector peers have a usable value for that metric --
   preferred per decision 0005, because a fixed "good P/S" threshold is
   meaningless across industries (CLAUDE.md section 3B/6 explicitly warns
   against treating valuation multiples as comparable across sectors).
2. A hand-picked absolute threshold curve (`threshold_score`) as a fallback
   when peer coverage is too thin to trust a percentile. These breakpoints
   are rough, manually chosen reference points, not empirically fit to any
   dataset -- treat them as "plausible generic bands," not ground truth.

Per CLAUDE.md section 4: a metric that cannot be computed for a company is
never scored as 0 or filled with an average -- it is simply absent from the
output. The same rule applies one level up: a category with zero computable
metrics scores `None` and is dropped from the composite, with the remaining
categories' weights re-normalized to fill the gap (decision 0005, decision 3).
With fewer than `MIN_CATEGORIES` categories left there is no composite at all
(decision 0005, decision 4).
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# Absolute-threshold fallback curves.
# ---------------------------------------------------------------------------
# Each entry is a list of (metric_value, score) breakpoints defining a
# piecewise-linear 0-100 mapping. These are deliberately simple, hand-picked
# reference points -- not fitted to historical data or any specific sector --
# per CLAUDE.md section 4's instruction not to treat a free/approximate number
# as more precise than it is. They exist only as a fallback for when too few
# sector peers are available to do a real relative comparison.
THRESHOLD_BREAKPOINTS: dict[str, list[tuple[float, float]]] = {
    "revenue_yoy_growth": [(-0.10, 0.0), (0.0, 40.0), (0.10, 70.0), (0.25, 100.0)],
    "net_income_yoy_growth": [(-0.10, 0.0), (0.0, 40.0), (0.10, 70.0), (0.25, 100.0)],
    "net_margin": [(0.0, 0.0), (0.10, 50.0), (0.25, 100.0)],
    "operating_cash_flow_margin": [(0.0, 0.0), (0.15, 50.0), (0.30, 100.0)],
    "cash_to_debt": [(0.0, 0.0), (0.5, 50.0), (1.5, 100.0)],
    "liabilities_to_assets": [(0.3, 100.0), (0.6, 50.0), (0.9, 0.0)],
    "price_to_sales": [(1.0, 100.0), (5.0, 50.0), (15.0, 0.0)],
    # Added per docs/decisions/0007-expanded-fundamentals-coverage.md.
    "price_to_earnings": [(10.0, 100.0), (20.0, 50.0), (40.0, 0.0)],
    "price_to_book": [(1.0, 100.0), (3.0, 50.0), (8.0, 0.0)],
    "price_to_free_cash_flow": [(10.0, 100.0), (20.0, 50.0), (40.0, 0.0)],
    "momentum_21d": [(-0.10, 0.0), (0.0, 50.0), (0.10, 100.0)],
    "momentum_63d": [(-0.15, 0.0), (0.0, 50.0), (0.20, 100.0)],
    "volatility_21d_annualized": [(0.15, 100.0), (0.35, 50.0), (0.60, 0.0)],
    "drawdown_from_recent_high": [(-0.35, 0.0), (-0.15, 50.0), (0.0, 100.0)],
    "relative_return_21d_vs_benchmark": [(-0.05, 0.0), (0.0, 50.0), (0.05, 100.0)],
}

# True = higher raw value is better for this metric. Used by `compute_score`
# to pick the right direction for `percentile_score`. Not used by
# `threshold_score` -- see that function's docstring for why.
METRIC_DIRECTION: dict[str, bool] = {
    "revenue_yoy_growth": True,
    "net_income_yoy_growth": True,
    "net_margin": True,
    "operating_cash_flow_margin": True,
    "cash_to_debt": True,
    "liabilities_to_assets": False,
    "price_to_sales": False,
    "price_to_earnings": False,
    "price_to_book": False,
    "price_to_free_cash_flow": False,
    "momentum_21d": True,
    "momentum_63d": True,
    "volatility_21d_annualized": False,
    "drawdown_from_recent_high": True,
    "relative_return_21d_vs_benchmark": True,
}

# NOTE: `rsi_14` and `zscore_vs_own_history` from desk/signals.py are
# deliberately excluded from METRIC_DIRECTION/THRESHOLD_BREAKPOINTS/
# CATEGORY_METRICS entirely. Both are extremity / mean-reversion indicators
# (how overbought/oversold, how far from the stock's own recent average) --
# there is no defensible "higher is better" or "lower is better" claim for
# either one, so they are not scored at all rather than being scored with a
# fabricated direction.

CATEGORY_METRICS: dict[str, list[str]] = {
    "growth": ["revenue_yoy_growth", "net_income_yoy_growth"],
    "profitability": ["net_margin", "operating_cash_flow_margin"],
    "financial_health": ["cash_to_debt", "liabilities_to_assets"],
    "valuation": ["price_to_sales", "price_to_earnings", "price_to_book", "price_to_free_cash_flow"],
    "quantitative_risk": [
        "momentum_21d",
        "momentum_63d",
        "volatility_21d_annualized",
        "drawdown_from_recent_high",
        "relative_return_21d_vs_benchmark",
    ],
}

CATEGORY_WEIGHTS: dict[str, float] = {
    "growth": 0.2,
    "profitability": 0.2,
    "financial_health": 0.2,
    "valuation": 0.2,
    "quantitative_risk": 0.2,
}

CATEGORY_LABELS: dict[str, str] = {
    "growth": "Growth",
    "profitability": "Profitability",
    "financial_health": "Financial health",
    "valuation": "Valuation",
    "quantitative_risk": "Quantitative & risk",
}

# Fewer same-sector peers than this for a given metric and the metric falls
# back to the absolute threshold curve instead of a percentile rank -- a
# percentile against 0 or 1 peers isn't a meaningful comparison.
MIN_SECTOR_PEERS = 2

# With fewer scored categories than this there is no composite: one or two
# categories aren't an overall view of a company. A chosen cut-off (a majority
# of the five), not one fitted to data.
MIN_CATEGORIES = 3


def percentile_score(value: float, peer_values: list[float], higher_is_better: bool) -> float:
    """Percentile rank of `value` against `peer_values` (peers only -- `value`
    itself must not be included), scored 0-100.

    For each peer, `value` "beats" it if `value` is on the better side per
    `higher_is_better`; an exact tie counts as half a win (neither clearly
    ahead nor behind). The score is the fraction of peers beaten, as a
    percentage. This is a standard percentile-rank formula, chosen over raw
    z-scores because it is robust to outliers and doesn't assume any
    particular distribution shape for the underlying metric.

    Raises `ValueError` on an empty peer list -- callers must check peer
    count against `MIN_SECTOR_PEERS` before calling this (see
    `compute_score`); there is no meaningful percentile against zero peers.
    """
    if not peer_values:
        raise ValueError("percentile_score requires at least one peer value")

    beaten = 0.0
    for peer in peer_values:
        if peer == value:
            beaten += 0.5
        elif higher_is_better and peer < value:
            beaten += 1.0
        elif not higher_is_better and peer > value:
            beaten += 1.0
    return round(beaten / len(peer_values) * 100, 2)


def threshold_score(value: float, breakpoints: list[tuple[float, float]], higher_is_better: bool) -> float:
    """Piecewise-linear 0-100 score for `value` against hand-picked
    `breakpoints` of (metric_value, score) pairs, clamped at the outer ends
    (never extrapolated past 0 or 100).

    Design note on `higher_is_better`: this parameter is informational only
    and does not change this function's behavior. The breakpoints themselves
    already encode direction -- e.g. Price/Sales breakpoints descend in score
    as the metric value rises, while revenue growth breakpoints ascend --
    and `threshold_score` just sorts by metric_value and interpolates. We
    kept the parameter (rather than dropping it) so every caller-visible
    scoring function in this module has the same signature, and so a reader
    scanning `compute_score` can see at a glance which direction each metric
    is supposed to go without needing to open THRESHOLD_BREAKPOINTS and infer
    it from the slope. It is deliberately unused in the body below.
    """
    del higher_is_better  # informational only -- see docstring.

    sorted_points = sorted(breakpoints, key=lambda bp: bp[0])
    if value <= sorted_points[0][0]:
        return round(sorted_points[0][1], 2)
    if value >= sorted_points[-1][0]:
        return round(sorted_points[-1][1], 2)

    for (x0, y0), (x1, y1) in zip(sorted_points, sorted_points[1:]):
        if x0 <= value <= x1:
            if x1 == x0:
                return round(y0, 2)
            fraction = (value - x0) / (x1 - x0)
            return round(y0 + fraction * (y1 - y0), 2)

    # Unreachable given the clamping above, but keeps the function total.
    return round(sorted_points[-1][1], 2)


def _score_metric(metric_key: str, value: float, peer_metrics_by_ticker: dict[str, dict[str, float]],
                   min_peers: int) -> dict:
    """Score a single metric, choosing sector-relative percentile vs. the
    absolute-threshold fallback based on how many peers have a usable value."""
    peer_values = [
        peer[metric_key]
        for peer in peer_metrics_by_ticker.values()
        if metric_key in peer
    ]
    higher_is_better = METRIC_DIRECTION[metric_key]

    if len(peer_values) >= min_peers:
        score = percentile_score(value, peer_values, higher_is_better)
        sector_adjusted = True
    else:
        score = threshold_score(value, THRESHOLD_BREAKPOINTS[metric_key], higher_is_better)
        sector_adjusted = False

    return {
        "value": value,
        "score": score,
        "sector_adjusted": sector_adjusted,
        "peer_count": len(peer_values),
    }


def compute_score(company_metrics: dict[str, float], peer_metrics_by_ticker: dict[str, dict[str, float]],
                   min_peers: int = MIN_SECTOR_PEERS) -> dict:
    """Score one company across the five categories in CATEGORY_METRICS and
    roll them up into a weighted composite.

    `company_metrics`: {metric_key: value} for the ticker being scored. Only
    keys that are also in THRESHOLD_BREAKPOINTS are scorable; any other key
    is ignored. A metric absent from this dict is treated as genuinely
    not-computable for this company and is skipped entirely -- never
    defaulted to 0 (CLAUDE.md section 4).

    `peer_metrics_by_ticker`: {peer_ticker: {metric_key: value}}, already
    filtered to same-sector peers by the caller -- this module has no concept
    of sectors. Each peer's inner dict may be missing any given metric too.

    Category score = unweighted mean of that category's computable metric
    scores (v1 scope per decision 0005 -- no per-metric sub-weights yet). A
    category with zero computable metrics scores None and is excluded from
    the composite; the remaining categories' CATEGORY_WEIGHTS are
    re-normalized to sum to 1 across just the present categories.

    With fewer than MIN_CATEGORIES scored categories, the composite is None
    and every weight stays 0. The categories that do have data keep their
    scores, so the caller can still show them.
    """
    categories: dict[str, dict] = {}
    category_raw_scores: dict[str, float] = {}

    for category, metric_keys in CATEGORY_METRICS.items():
        metrics: dict[str, dict] = {}
        for metric_key in metric_keys:
            if metric_key not in company_metrics:
                continue
            metrics[metric_key] = _score_metric(
                metric_key, company_metrics[metric_key], peer_metrics_by_ticker, min_peers
            )

        if metrics:
            category_score = round(sum(m["score"] for m in metrics.values()) / len(metrics), 2)
            category_raw_scores[category] = category_score
        else:
            category_score = None

        categories[category] = {
            "label": CATEGORY_LABELS[category],
            "score": category_score,
            "weight": 0.0,  # filled in below if enough categories are present
            "metrics": metrics,
        }

    present_weight_sum = sum(CATEGORY_WEIGHTS[c] for c in category_raw_scores)
    composite = None
    if len(category_raw_scores) >= MIN_CATEGORIES:
        composite = 0.0
        for category, score in category_raw_scores.items():
            renormalized_weight = CATEGORY_WEIGHTS[category] / present_weight_sum
            categories[category]["weight"] = round(renormalized_weight, 4)
            composite += renormalized_weight * score
        composite = round(composite, 2)

    return {
        "composite": composite,
        "categories": categories,
    }
