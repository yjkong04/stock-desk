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


def test_moving_average():
    assert metrics.moving_average([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    assert metrics.moving_average([1, 2], 3) == [None, None]
    assert metrics.moving_average([], 3) == []
    assert metrics.moving_average([5, 5, 5], 1) == [5.0, 5.0, 5.0]


def test_trailing_sum():
    assert metrics.trailing_sum([10, 20, 30, 40, 50], n=4) == [None, None, None, 100, 140]
    assert metrics.trailing_sum([1, 2], n=4) == [None, None]
    assert metrics.trailing_sum([], n=4) == []
    assert metrics.trailing_sum([5, 5, 5], n=1) == [5, 5, 5]
