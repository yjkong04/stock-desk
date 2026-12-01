from desk import valuation


def _fact(value, period_end="2026-09-30"):
    return {"value": value, "period_end": period_end, "form": "10-Q", "tag": "x", "start": None}


def test_all_ratios_computable_when_all_inputs_present():
    fundamentals = {
        "revenue": _fact(100),
        "net_income": _fact(10),
        "operating_cash_flow": _fact(15),
        "cash": _fact(50),
        "long_term_debt": _fact(25),
        "total_assets": _fact(200),
        "total_liabilities": _fact(80),
    }
    result = valuation.compute_ratios(fundamentals, market_cap=1000)

    assert result["price_to_sales"]["value"] == 10.0
    assert result["price_to_sales"]["category"] == "valuation"
    assert result["price_to_sales"]["inputs"] == ["market_cap", "revenue"]

    assert result["net_margin"]["value"] == 0.1
    assert result["operating_cash_flow_margin"]["value"] == 0.15
    assert result["cash_to_debt"]["value"] == 2.0
    assert result["liabilities_to_assets"]["value"] == 0.4

    # every entry carries the shared shape
    for ratio in result.values():
        assert set(ratio) == {"value", "label", "category", "as_of", "inputs"}


def test_ratio_absent_when_required_fundamentals_key_missing():
    fundamentals = {"net_income": _fact(10)}  # no revenue at all
    result = valuation.compute_ratios(fundamentals, market_cap=1000)
    assert "price_to_sales" not in result
    assert "net_margin" not in result
    assert "operating_cash_flow_margin" not in result


def test_ratio_absent_when_denominator_zero_no_zero_division():
    fundamentals = {
        "cash": _fact(50),
        "long_term_debt": _fact(0),  # company reports zero long-term debt
    }
    result = valuation.compute_ratios(fundamentals, market_cap=None)
    assert "cash_to_debt" not in result


def test_market_cap_none_skips_price_to_sales_but_not_others():
    fundamentals = {
        "revenue": _fact(100),
        "net_income": _fact(10),
    }
    result = valuation.compute_ratios(fundamentals, market_cap=None)
    assert "price_to_sales" not in result
    assert result["net_margin"]["value"] == 0.1


def test_empty_fundamentals_returns_empty_dict():
    assert valuation.compute_ratios({}, market_cap=1000) == {}


def test_negative_net_income_is_a_valid_result():
    fundamentals = {"revenue": _fact(100), "net_income": _fact(-30)}
    result = valuation.compute_ratios(fundamentals, market_cap=None)
    assert result["net_margin"]["value"] == -0.3


def test_missing_ratio_reasons_covers_claude_md_valuation_gaps():
    reasons = valuation.missing_ratio_reasons()
    for key in ("price_to_earnings", "forward_price_to_earnings", "price_to_book",
                "ev_to_ebitda", "price_to_free_cash_flow"):
        assert key in reasons
        assert isinstance(reasons[key], str) and reasons[key]
