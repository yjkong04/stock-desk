from datetime import date

import pytest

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
        "stockholders_equity": _fact(120),
        "capital_expenditures": _fact(5),
    }
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)

    assert result["price_to_sales"]["value"] == 10.0
    assert result["price_to_sales"]["category"] == "valuation"
    assert result["price_to_sales"]["inputs"] == ["market_cap", "revenue"]

    assert result["net_margin"]["value"] == 0.1
    assert result["operating_cash_flow_margin"]["value"] == 0.15
    assert result["cash_to_debt"]["value"] == 2.0
    assert result["liabilities_to_assets"]["value"] == 0.4
    assert result["price_to_earnings"]["value"] == 100.0
    assert result["price_to_book"]["value"] == pytest.approx(1000 / 120, abs=1e-4)
    assert result["price_to_free_cash_flow"]["value"] == 100.0  # 1000 / (15 - 5)

    # every entry carries the shared shape
    for ratio in result.values():
        assert set(ratio) == {"value", "label", "category", "as_of", "inputs"}


def test_price_multiples_use_the_year_not_the_latest_quarter():
    quarter = {"revenue": _fact(1000), "net_income": _fact(150), "operating_cash_flow": _fact(200),
               "capital_expenditures": _fact(50)}
    year = {"revenue": _fact(3700), "net_income": _fact(510), "operating_cash_flow": _fact(740),
            "capital_expenditures": _fact(182)}
    result = valuation.compute_ratios(quarter, year, market_cap=12_000)
    assert result["price_to_sales"]["value"] == pytest.approx(12_000 / 3700, abs=1e-4)
    assert result["price_to_earnings"]["value"] == pytest.approx(12_000 / 510, abs=1e-4)
    assert result["price_to_free_cash_flow"]["value"] == pytest.approx(12_000 / 558, abs=1e-4)
    assert result["operating_cash_flow_margin"]["value"] == 0.2
    assert result["net_margin"]["value"] == 0.15  # still the latest period


def test_price_multiples_left_out_without_a_full_year():
    result = valuation.compute_ratios({"revenue": _fact(1000), "net_income": _fact(150)}, {}, market_cap=12_000)
    assert set(result) == {"net_margin"}


def test_cash_flow_ratios_need_matching_year_ends():
    year = {"revenue": _fact(100), "operating_cash_flow": _fact(20),
            "capital_expenditures": _fact(5, period_end="2026-06-30")}
    assert "price_to_free_cash_flow" not in valuation.compute_ratios(year, year, market_cap=1000)
    year["revenue"] = _fact(100, period_end="2026-06-30")
    assert "operating_cash_flow_margin" not in valuation.compute_ratios(year, year, market_cap=1000)


def test_net_margin_left_out_when_period_ends_differ():
    # Revenue and net income reported for different window ends -- dividing
    # across them would be meaningless, so net_margin must be absent.
    fundamentals = {
        "revenue": _fact(100, period_end="2026-09-30"),
        "net_income": _fact(10, period_end="2026-06-30"),
    }
    assert "net_margin" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)


def test_net_margin_left_out_when_starts_differ():
    # Same period_end, but one spans a quarter and the other spans the
    # year-to-date (different start) -- still not divisible.
    fundamentals = {
        "revenue": {"value": 100, "period_end": "2026-09-30", "form": "10-Q", "tag": "x", "start": "2026-07-01"},
        "net_income": {"value": 10, "period_end": "2026-09-30", "form": "10-Q", "tag": "x", "start": "2026-01-01"},
    }
    assert "net_margin" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)


def test_net_margin_computed_when_periods_match():
    fundamentals = {
        "revenue": {"value": 100, "period_end": "2026-09-30", "form": "10-Q", "tag": "x", "start": "2026-07-01"},
        "net_income": {"value": 10, "period_end": "2026-09-30", "form": "10-Q", "tag": "x", "start": "2026-07-01"},
    }
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert result["net_margin"]["value"] == 0.1


def test_ratio_absent_when_required_fundamentals_key_missing():
    fundamentals = {"net_income": _fact(10)}  # no revenue at all
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)
    assert "price_to_sales" not in result
    assert "net_margin" not in result
    assert "operating_cash_flow_margin" not in result


def test_ratio_absent_when_denominator_zero_no_zero_division():
    fundamentals = {
        "cash": _fact(50),
        "long_term_debt": _fact(0),  # company reports zero long-term debt
    }
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert "cash_to_debt" not in result


def test_price_to_sales_absent_when_trailing_revenue_is_zero():
    # Zero revenue is reported, not missing — still not a usable P/S denominator.
    fundamentals = {"revenue": _fact(0)}
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)
    assert "price_to_sales" not in result


def test_liabilities_to_assets_absent_when_total_assets_are_zero():
    fundamentals = {
        "total_liabilities": _fact(50),
        "total_assets": _fact(0),
    }
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert "liabilities_to_assets" not in result


def test_market_cap_none_skips_price_to_sales_but_not_others():
    fundamentals = {
        "revenue": _fact(100),
        "net_income": _fact(10),
    }
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert "price_to_sales" not in result
    assert result["net_margin"]["value"] == 0.1


def test_empty_fundamentals_returns_empty_dict():
    assert valuation.compute_ratios({}, {}, market_cap=1000) == {}


def test_negative_net_income_is_a_valid_result():
    fundamentals = {"revenue": _fact(100), "net_income": _fact(-30)}
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert result["net_margin"]["value"] == -0.3


def test_missing_ratio_reasons_covers_remaining_claude_md_valuation_gaps():
    reasons = valuation.missing_ratio_reasons()
    for key in ("forward_price_to_earnings", "ev_to_ebitda"):
        assert key in reasons
        assert isinstance(reasons[key], str) and reasons[key]
    # P/E, P/B, P/FCF were unlocked by decision 0007 and should no longer be listed as missing.
    for key in ("price_to_earnings", "price_to_book", "price_to_free_cash_flow"):
        assert key not in reasons


def test_price_to_earnings_skipped_when_net_income_not_positive():
    fundamentals = {"net_income": _fact(0)}
    assert "price_to_earnings" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)
    fundamentals = {"net_income": _fact(-10)}
    assert "price_to_earnings" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)


def test_price_to_book_skipped_when_stockholders_equity_missing_or_non_positive():
    assert "price_to_book" not in valuation.compute_ratios({}, {}, market_cap=1000)
    fundamentals = {"stockholders_equity": _fact(0)}
    assert "price_to_book" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)


def test_price_to_book_absent_when_stockholders_equity_is_negative():
    # Negative book equity is reported, not missing — P/B is still not meaningful.
    fundamentals = {"stockholders_equity": _fact(-40)}
    assert "price_to_book" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)


def test_price_to_free_cash_flow_skipped_when_free_cash_flow_not_positive():
    # capex exceeds operating cash flow -- free cash flow is negative, ratio shouldn't appear
    fundamentals = {"operating_cash_flow": _fact(5), "capital_expenditures": _fact(10)}
    assert "price_to_free_cash_flow" not in valuation.compute_ratios(fundamentals, fundamentals, market_cap=1000)


def test_new_valuation_ratios_skipped_when_market_cap_missing():
    fundamentals = {"net_income": _fact(10), "stockholders_equity": _fact(50),
                    "operating_cash_flow": _fact(15), "capital_expenditures": _fact(5)}
    result = valuation.compute_ratios(fundamentals, fundamentals, market_cap=None)
    assert "price_to_earnings" not in result
    assert "price_to_book" not in result
    assert "price_to_free_cash_flow" not in result


def test_growth_rate_computed_from_period_one_year_earlier():
    history = {"revenue": [_fact(80, "2025-09-30"), _fact(100, "2026-09-30")]}
    result = valuation.compute_growth_rates(history)
    assert result["revenue_yoy_growth"] == {"value": 0.25, "label": "Revenue growth (YoY)",
                                            "category": "growth", "as_of": "2026-09-30", "inputs": ["revenue"]}


def test_growth_rate_absent_when_no_period_close_to_one_year_prior():
    # only a quarter ago, not a year -- no YoY comparison should be fabricated
    history = {"revenue": [_fact(90, "2026-06-30"), _fact(100, "2026-09-30")]}
    assert valuation.compute_growth_rates(history) == {}


def test_growth_rate_absent_when_only_one_period_reported():
    assert valuation.compute_growth_rates({"revenue": [_fact(100)]}) == {}


def test_growth_rate_absent_when_prior_value_is_zero():
    history = {"revenue": [_fact(0, "2025-09-30"), _fact(100, "2026-09-30")]}
    assert valuation.compute_growth_rates(history) == {}


def test_growth_rate_negative_base_uses_absolute_value_for_sign():
    # net income improves from a loss of -100 to a smaller loss of -50: a real improvement,
    # so growth should read positive, not negative.
    history = {"net_income": [_fact(-100, "2025-09-30"), _fact(-50, "2026-09-30")]}
    result = valuation.compute_growth_rates(history)
    assert result["net_income_yoy_growth"]["value"] == 0.5


def test_growth_rate_picks_closest_period_within_tolerance():
    # Two candidate priors both within YOY_TOLERANCE_DAYS of the one-year mark.
    # Target prior is 2025-09-30; 2025-08-25 is 36 days away, 2025-09-20 is 10.
    # A "prefer farther" fault would pick 70 and report ~42.9% growth instead of 25%.
    history = {"revenue": [_fact(70, "2025-08-25"), _fact(80, "2025-09-20"), _fact(100, "2026-09-30")]}
    result = valuation.compute_growth_rates(history)
    assert result["revenue_yoy_growth"]["value"] == pytest.approx(100 / 80 - 1)


def test_growth_rates_empty_history_returns_empty_dict():
    assert valuation.compute_growth_rates({}) == {}


def test_recent_leaves_out_metrics_whose_newest_period_is_old():
    history = {"revenue": [_fact(1, period_end="2014-09-30")],
               "net_income": [_fact(1, period_end="2014-09-30"), _fact(2, period_end="2026-09-30")]}
    assert valuation.recent(history, date(2026, 12, 30)) == {"net_income": history["net_income"]}


def test_recent_keeps_a_third_quarter_until_the_next_first_quarter_is_filed():
    # Companies don't file a fourth quarter, so in early May the newest quarter can still be September's.
    history = {"revenue": [_fact(1, period_end="2026-09-30")]}
    assert valuation.recent(history, date(2027, 5, 17)) == history
    assert valuation.recent(history, date(2027, 7, 1)) == {}


def test_cash_to_debt_as_of_is_the_oldest_input_date():
    # PG/BAC-style mixed dates: stamping only the debt date would hide 2019 cash behind 2026-09-30.
    fundamentals = {
        "cash": _fact(50, period_end="2026-03-31"),
        "long_term_debt": _fact(25, period_end="2026-09-30"),
    }
    result = valuation.compute_ratios(fundamentals, {}, market_cap=None)
    assert result["cash_to_debt"]["as_of"] == "2026-03-31"


def test_cash_to_debt_omitted_when_any_input_is_stale_for_today():
    fundamentals = {
        "cash": _fact(50, period_end="2019-09-30"),
        "long_term_debt": _fact(25, period_end="2026-09-30"),
    }
    assert "cash_to_debt" not in valuation.compute_ratios(
        fundamentals, {}, market_cap=None, today=date(2026, 12, 30))


def test_liabilities_to_assets_as_of_is_min_of_both_inputs():
    fundamentals = {
        "total_assets": _fact(1000, period_end="2026-09-30"),
        "total_liabilities": _fact(400, period_end="2026-06-30"),
    }
    result = valuation.compute_ratios(fundamentals, {}, market_cap=None)
    assert result["liabilities_to_assets"]["as_of"] == "2026-06-30"


def test_latest_fresh_drops_abandoned_tag_series():
    # Newest equity point is from 2015 — metric disappears; cash stays.
    history = {
        "stockholders_equity": [_fact(30, "2015-06-30")],
        "cash": [_fact(50, "2026-09-30")],
    }
    assert valuation.latest_fresh(history, date(2026, 12, 30)) == {"cash": history["cash"][-1]}
