import pytest

from desk.rules import PortfolioState, apply_rules

CASH_ONLY = PortfolioState(cash=10_000.0)
MOSTLY_AAA = PortfolioState(cash=1_000.0, holdings_value={"AAA": 9_000.0})


def test_portfolio_value():
    assert MOSTLY_AAA.portfolio_value == 10_000.0


def test_buy_within_limits_unchanged():
    r = apply_rules("buy", "BBB", 0.10, CASH_ONLY)
    assert r.size_pct == pytest.approx(0.10) and r.note is None


def test_buy_capped_at_position_limit():
    r = apply_rules("buy", "BBB", 0.30, CASH_ONLY)
    assert r.size_pct == pytest.approx(0.20)
    assert r.note is not None and "20%" in r.note


def test_buy_capped_by_cash():
    r = apply_rules("buy", "BBB", 0.15, MOSTLY_AAA)
    assert r.size_pct == pytest.approx(0.10)
    assert r.note is not None and "cash" in r.note


def test_buy_dropped_when_already_over_limit():
    r = apply_rules("buy", "AAA", 0.15, MOSTLY_AAA)
    assert r.size_pct == 0
    assert r.note is not None and "20%" in r.note


def test_sell_within_holding():
    assert apply_rules("sell", "AAA", 0.50, MOSTLY_AAA).size_pct == pytest.approx(0.50)


def test_sell_capped_at_shares_held():
    r = apply_rules("sell", "AAA", 0.95, MOSTLY_AAA)
    assert r.size_pct == pytest.approx(0.90)
    assert r.note is not None and "held" in r.note


def test_sell_without_position_is_dropped():
    r = apply_rules("sell", "ZZZ", 0.10, MOSTLY_AAA)
    assert r.size_pct == 0
    assert r.note is not None and "short" in r.note


def test_hold_and_zero_size():
    assert apply_rules("hold", "AAA", 0.0, CASH_ONLY) == apply_rules("buy", "AAA", 0.0, CASH_ONLY)
    assert apply_rules("hold", "AAA", 0.0, CASH_ONLY).size_pct == 0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_size_is_dropped(bad):
    assert apply_rules("buy", "BBB", bad, CASH_ONLY).size_pct == 0
    assert apply_rules("sell", "AAA", bad, MOSTLY_AAA).size_pct == 0


def test_non_finite_portfolio_value_is_dropped():
    state = PortfolioState(cash=1_000.0, holdings_value={"AAA": float("inf")})
    assert apply_rules("buy", "BBB", 0.10, state).size_pct == 0
