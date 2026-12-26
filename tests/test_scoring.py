import pytest

from desk import scoring


# ---------------------------------------------------------------------------
# percentile_score
# ---------------------------------------------------------------------------

def test_percentile_score_all_peers_beaten():
    assert scoring.percentile_score(10, [5, 8], higher_is_better=True) == 100.0


def test_percentile_score_half_peers_beaten():
    assert scoring.percentile_score(10, [5, 15], higher_is_better=True) == 50.0


def test_percentile_score_tie_counts_as_half():
    assert scoring.percentile_score(10, [10, 5], higher_is_better=True) == 75.0


def test_percentile_score_lower_is_better():
    # value=10 beats peer 15 (15 > 10, worse when lower is better), loses to peer 5.
    assert scoring.percentile_score(10, [5, 15], higher_is_better=False) == 50.0


def test_percentile_score_empty_peers_raises():
    with pytest.raises(ValueError):
        scoring.percentile_score(10, [], higher_is_better=True)


# ---------------------------------------------------------------------------
# threshold_score
# ---------------------------------------------------------------------------

def test_threshold_score_exact_breakpoints():
    bps = scoring.THRESHOLD_BREAKPOINTS["net_margin"]
    assert scoring.threshold_score(0.0, bps, True) == 0.0
    assert scoring.threshold_score(0.10, bps, True) == 50.0
    assert scoring.threshold_score(0.25, bps, True) == 100.0


def test_threshold_score_interpolates_linearly():
    bps = scoring.THRESHOLD_BREAKPOINTS["net_margin"]  # (0.0, 0.0), (0.10, 50.0), (0.25, 100.0)
    assert scoring.threshold_score(0.05, bps, True) == 25.0


def test_threshold_score_clamps_beyond_outer_breakpoints():
    bps = scoring.THRESHOLD_BREAKPOINTS["net_margin"]
    assert scoring.threshold_score(-1.0, bps, True) == 0.0
    assert scoring.threshold_score(10.0, bps, True) == 100.0


def test_threshold_score_lower_is_better_metric():
    bps = scoring.THRESHOLD_BREAKPOINTS["price_to_sales"]  # [(1.0, 100.0), (5.0, 50.0), (15.0, 0.0)]
    assert scoring.threshold_score(1.0, bps, False) == 100.0
    assert scoring.threshold_score(5.0, bps, False) == 50.0
    assert scoring.threshold_score(15.0, bps, False) == 0.0
    assert scoring.threshold_score(0.0, bps, False) == 100.0  # clamp below lowest value
    assert scoring.threshold_score(100.0, bps, False) == 0.0  # clamp above highest value


def test_threshold_score_unsorted_breakpoints_still_works():
    bps = [(0.25, 100.0), (0.0, 0.0), (0.10, 50.0)]
    assert scoring.threshold_score(0.05, bps, True) == 25.0


# ---------------------------------------------------------------------------
# compute_score
# ---------------------------------------------------------------------------

def _full_company_metrics():
    return {
        "revenue_yoy_growth": 0.15,
        "net_income_yoy_growth": 0.10,
        "net_margin": 0.12,
        "operating_cash_flow_margin": 0.18,
        "cash_to_debt": 0.8,
        "liabilities_to_assets": 0.5,
        "price_to_sales": 4.0,
        "momentum_21d": 0.05,
        "momentum_63d": 0.08,
        "volatility_21d_annualized": 0.25,
        "drawdown_from_recent_high": -0.10,
        "relative_return_21d_vs_benchmark": 0.02,
    }


def _peers_with_two_each(company_metrics):
    """Two peers, each with slightly different values for every metric the
    company has, so every metric clears MIN_SECTOR_PEERS."""
    peer_a = {k: v * 0.9 for k, v in company_metrics.items()}
    peer_b = {k: v * 1.1 for k, v in company_metrics.items()}
    return {"PEER_A": peer_a, "PEER_B": peer_b}


def test_compute_score_full_sector_adjusted():
    company_metrics = _full_company_metrics()
    peers = _peers_with_two_each(company_metrics)
    result = scoring.compute_score(company_metrics, peers)

    # Every metric scored sector-adjusted.
    for category in result["categories"].values():
        for metric in category["metrics"].values():
            assert metric["sector_adjusted"] is True
            assert metric["peer_count"] == 2

    # Every category present, full equal weight.
    category_scores = []
    for category_key, category in result["categories"].items():
        assert category["score"] is not None
        assert category["weight"] == pytest.approx(0.2)
        category_scores.append(category["score"])

    expected_composite = round(sum(category_scores) / len(category_scores), 2)
    assert result["composite"] == pytest.approx(expected_composite)


def test_compute_score_missing_category_renormalizes():
    company_metrics = _full_company_metrics()
    del company_metrics["price_to_sales"]  # removes the only valuation metric
    peers = _peers_with_two_each(_full_company_metrics())

    result = scoring.compute_score(company_metrics, peers)

    assert result["categories"]["valuation"]["score"] is None
    assert result["categories"]["valuation"]["weight"] == 0.0
    assert result["categories"]["valuation"]["metrics"] == {}

    for category_key, category in result["categories"].items():
        if category_key == "valuation":
            continue
        assert category["weight"] == pytest.approx(0.25)

    assert result["composite"] is not None


@pytest.mark.parametrize("scored, has_composite", [(1, False), (2, False), (3, True), (4, True), (5, True)])
def test_composite_needs_three_scored_categories(scored, has_composite):
    keep = list(scoring.CATEGORY_METRICS)[-scored:]  # the last one is price-only, like CHRL in the bug report
    company_metrics = {k: v for k, v in _full_company_metrics().items()
                       if any(k in scoring.CATEGORY_METRICS[c] for c in keep)}

    result = scoring.compute_score(company_metrics, {})

    assert (result["composite"] is not None) is has_composite
    weights = [c["weight"] for c in result["categories"].values()]
    assert sum(weights) == pytest.approx(1.0 if has_composite else 0.0, abs=0.001)
    # What could be scored is still there, with or without a composite.
    assert {name for name, c in result["categories"].items() if c["score"] is not None} == set(keep)


def test_compute_score_one_peer_falls_back_to_threshold():
    company_metrics = {"net_margin": 0.10}
    peers = {"PEER_A": {"net_margin": 0.05}}  # only 1 peer, below MIN_SECTOR_PEERS

    result = scoring.compute_score(company_metrics, peers)
    metric = result["categories"]["profitability"]["metrics"]["net_margin"]
    assert metric["sector_adjusted"] is False
    assert metric["peer_count"] == 1
    assert metric["score"] == 50.0  # exact threshold breakpoint for net_margin at 0.10


def test_compute_score_zero_peers_falls_back_to_threshold():
    company_metrics = {"net_margin": 0.10}
    peers = {"PEER_A": {}}  # peer exists but has no net_margin value

    result = scoring.compute_score(company_metrics, peers)
    metric = result["categories"]["profitability"]["metrics"]["net_margin"]
    assert metric["sector_adjusted"] is False
    assert metric["peer_count"] == 0
    assert metric["score"] == 50.0


def test_compute_score_all_categories_present_but_no_peers_still_scores():
    company_metrics = _full_company_metrics()
    peers: dict[str, dict] = {}  # no peers at all

    result = scoring.compute_score(company_metrics, peers)

    for category in result["categories"].values():
        for metric in category["metrics"].values():
            assert metric["sector_adjusted"] is False
            assert metric["peer_count"] == 0

    assert result["composite"] is not None
    assert isinstance(result["composite"], float)


def test_compute_score_empty_company_metrics():
    result = scoring.compute_score({}, {})

    assert result["composite"] is None
    for category in result["categories"].values():
        assert category["score"] is None
        assert category["weight"] == 0.0
        assert category["metrics"] == {}

    # All five categories still present as keys even though none scored.
    assert set(result["categories"].keys()) == set(scoring.CATEGORY_METRICS.keys())


def test_pe_pb_pfcf_wired_consistently_into_valuation_category():
    for key in ("price_to_earnings", "price_to_book", "price_to_free_cash_flow"):
        assert key in scoring.CATEGORY_METRICS["valuation"]
        assert key in scoring.METRIC_DIRECTION
        assert scoring.METRIC_DIRECTION[key] is False  # lower is cheaper/better, like price_to_sales
        assert key in scoring.THRESHOLD_BREAKPOINTS


def test_compute_score_scores_new_valuation_ratios_via_threshold_fallback():
    company_metrics = {"price_to_earnings": 15.0, "price_to_book": 2.0, "price_to_free_cash_flow": 18.0}
    result = scoring.compute_score(company_metrics, {})
    valuation = result["categories"]["valuation"]["metrics"]
    assert valuation["price_to_earnings"]["sector_adjusted"] is False
    assert valuation["price_to_earnings"]["score"] == scoring.threshold_score(
        15.0, scoring.THRESHOLD_BREAKPOINTS["price_to_earnings"], False)
    assert valuation["price_to_book"]["score"] == scoring.threshold_score(
        2.0, scoring.THRESHOLD_BREAKPOINTS["price_to_book"], False)
    assert valuation["price_to_free_cash_flow"]["score"] == scoring.threshold_score(
        18.0, scoring.THRESHOLD_BREAKPOINTS["price_to_free_cash_flow"], False)
