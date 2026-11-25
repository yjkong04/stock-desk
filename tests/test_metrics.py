import pytest

from desk import metrics


def test_total_return():
    assert metrics.total_return([100, 110]) == pytest.approx(0.10)
    assert metrics.total_return([]) is None
    assert metrics.total_return([0, 5]) is None


def test_max_drawdown():
    assert metrics.max_drawdown([100, 120, 90, 130]) == pytest.approx(-0.25)
    assert metrics.max_drawdown([100, 101, 102]) == 0
    assert metrics.max_drawdown([]) == 0
