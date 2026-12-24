import pytest

from desk import signals


def test_momentum():
    assert signals.momentum([100] * 22 + [110], 21) == pytest.approx(0.10)
    assert signals.momentum([100, 101], 5) is None


def test_volatility_flat_series_is_zero():
    assert signals.volatility([100.0] * 22, n=21) == pytest.approx(0.0)
    assert signals.volatility([100.0], n=21) is None


def test_zscore():
    closes = [100.0] * 19 + [110.0]
    z = signals.zscore(closes)
    assert z is not None and z > 0
    assert signals.zscore([100.0] * 5) is None  # too short


def test_zscore_constant_series_is_none():
    assert signals.zscore([100.0] * 25) is None  # zero std dev


def test_drawdown_from_high():
    assert signals.drawdown_from_high([100, 120, 90]) == pytest.approx(-0.25)
    assert signals.drawdown_from_high([]) is None


def test_rsi_all_gains_is_100():
    closes = [100 + i for i in range(16)]
    assert signals.rsi(closes, n=14) == pytest.approx(100.0)


def test_rsi_needs_history():
    assert signals.rsi([100, 101], n=14) is None


def test_compute_returns_none_below_minimum_history():
    assert signals.compute([100.0] * 10) is None


def test_compute_drops_none_entries():
    closes = [100.0] * 25
    out = signals.compute(closes)
    assert out is not None
    assert "zscore_vs_own_history" not in out  # flat series => undefined zscore, not reported as 0


def test_compute_includes_relative_return_vs_benchmark():
    ticker = [100.0] * 21 + [110.0]
    bench = [100.0] * 21 + [102.0]
    out = signals.compute(ticker, bench)
    assert out is not None
    assert out["relative_return_21d_vs_benchmark"] == pytest.approx(0.10 - 0.02)


def test_anomaly_flags_on_extreme_signals():
    flags = signals.anomaly_flags({"zscore_vs_own_history": 2.5, "drawdown_from_recent_high": -0.3,
                                   "rsi_14": 85, "momentum_21d": 0.3})
    assert len(flags) == 4


def test_anomaly_flags_empty_when_nothing_extreme():
    flags = signals.anomaly_flags({"zscore_vs_own_history": 0.5, "drawdown_from_recent_high": -0.05,
                                   "rsi_14": 50, "momentum_21d": 0.02})
    assert flags == []
