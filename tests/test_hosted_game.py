"""Hosted-game settlement (Option A): sizing, splits, NYSE spans, streaks, S&P 500 labeling."""
from __future__ import annotations

import math
from datetime import date

import pytest

from desk import db, hosted_game as hg
from desk import market_calendar as mc
from tests.helpers import seed_prices

# Contiguous NYSE window that includes a weekend and Christmas 2025.
SESSIONS = mc.sessions(date(2025, 12, 22), date(2026, 1, 16))


def _seed_opens(conn, ticker: str, opens: dict[date, float]) -> None:
    seed_prices(conn, ticker, {d: (o, o) for d, o in opens.items()})


def _flat_bench(conn, sessions: list[date], level: float = 500.0) -> None:
    _seed_opens(conn, "SPY", {d: level for d in sessions})


def _claude_holds(slate: list[str]) -> list[hg.Pick]:
    return hg.default_claude_picks(slate, {})


def test_starting_balance_is_ten_thousand_not_local_portfolio_default():
    bal = hg.starting_balances()
    assert bal == hg.Balances(you=10_000.0, claude=10_000.0, sp500=10_000.0)
    assert hg.STARTING_BALANCE == 10_000.0
    assert hg.DEFAULT_ALLOCATION_PCT == 20


def test_default_twenty_percent_sizing_at_ten_thousand():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    _flat_bench(conn, SESSIONS[:5])
    for t, end in zip(slate, [110.0, 100.0, 100.0, 100.0, 100.0]):
        _seed_opens(conn, t, {day: 100.0, nxt: end})

    picks = [hg.Pick(t, "beat", 20) for t in slate]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    # One Beat card at 20% earns +10%; four Beats flat; remainder 0%. Portfolio +2%.
    assert result.you_attributions[0].allocation_pct == 20
    assert abs(result.you_attributions[0].dollar_vs_sp500 - 200.0) < 1e-9  # 10k * 0.2 * 0.10
    assert abs(result.balances.you - 10_200.0) < 1e-9
    assert abs(result.balances.sp500 - 10_000.0) < 1e-9


def test_custom_conviction_sizing_35_35_10_10_10():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _flat_bench(conn, [day, nxt])
    opens = {"A": 110.0, "B": 110.0, "C": 100.0, "D": 100.0, "E": 100.0}
    for t, end in opens.items():
        _seed_opens(conn, t, {day: 100.0, nxt: end})
    picks = [
        hg.Pick("A", "beat", 35), hg.Pick("B", "beat", 35),
        hg.Pick("C", "beat", 10), hg.Pick("D", "beat", 10), hg.Pick("E", "beat", 10),
    ]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    # 0.35*0.10 + 0.35*0.10 = 0.07 → +$700
    assert abs(result.balances.you - 10_700.0) < 1e-9
    assert abs(result.you_attributions[0].dollar_vs_sp500 - 350.0) < 1e-9


def test_concentrated_50_50_zero_elsewhere():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _flat_bench(conn, [day, nxt])
    for t in slate:
        _seed_opens(conn, t, {day: 100.0, nxt: 120.0 if t in ("A", "B") else 100.0})
    picks = [
        hg.Pick("A", "beat", 50), hg.Pick("B", "beat", 50),
        hg.Pick("C", "trail", 0), hg.Pick("D", "trail", 0), hg.Pick("E", "trail", 0),
    ]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    assert abs(result.balances.you - 12_000.0) < 1e-9
    assert result.remainder_pct == 0


def test_all_zero_allocation_tracks_sp500_exactly():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 105.0})
    for t in slate:
        _seed_opens(conn, t, {day: 50.0, nxt: 80.0})  # stocks soar; ignored at 0%
    picks = [hg.Pick(t, "beat", 0) for t in slate]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    assert abs(result.balances.you - result.balances.sp500) < 1e-9
    assert abs(result.you_return - result.sp500_return) < 1e-9
    assert all(abs(a.dollar_vs_sp500) < 1e-12 for a in result.you_attributions)


def test_all_trail_tracks_sp500_exactly():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _seed_opens(conn, "SPY", {day: 200.0, nxt: 190.0})
    for t in slate:
        _seed_opens(conn, t, {day: 100.0, nxt: 50.0})
    picks = [hg.Pick(t, "trail", 20) for t in slate]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    assert abs(result.balances.you - result.balances.sp500) < 1e-9
    assert abs(result.balances.you - 9_500.0) < 1e-9


def test_partial_slate_one_of_five_defaults_rest_to_sp500():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 100.0})
    _seed_opens(conn, "A", {day: 100.0, nxt: 110.0})
    for t in slate[1:]:
        _seed_opens(conn, t, {day: 100.0, nxt: 50.0})
    picks = [hg.Pick("A", "beat", 20)]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    assert result.remainder_pct == 80
    assert abs(result.balances.you - 10_200.0) < 1e-9


def test_partial_slate_three_of_five():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _flat_bench(conn, [day, nxt])
    for t, end in zip(slate, [110.0, 110.0, 110.0, 50.0, 50.0]):
        _seed_opens(conn, t, {day: 100.0, nxt: end})
    picks = [hg.Pick("A", "beat", 20), hg.Pick("B", "beat", 20), hg.Pick("C", "beat", 20)]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate, streak=hg.StreakState(),
    )
    assert result.remainder_pct == 40
    assert abs(result.balances.you - 10_600.0) < 1e-9


def test_missed_day_tracks_sp500_and_resets_streak():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 110.0})
    streak = hg.StreakState(current=4, best=4, last_played_session=SESSIONS[0])
    result = hg.missed_day(
        conn, session_date=day, balances=hg.starting_balances(), streak=streak,
    )
    assert result.played is False
    assert abs(result.balances.you - result.balances.sp500) < 1e-9
    assert abs(result.balances.you - 11_000.0) < 1e-9
    assert result.streak.current == 0
    assert result.streak.best == 4
    assert result.streak.last_played_session == SESSIONS[0]


@pytest.mark.parametrize(
    "bad",
    [
        [hg.Pick("A", "beat", -5)],
        [hg.Pick("A", "beat", 55)],
        [hg.Pick("A", "beat", 17)],
        [hg.Pick("A", "beat", 20), hg.Pick("B", "beat", 20), hg.Pick("C", "beat", 20),
         hg.Pick("D", "beat", 20), hg.Pick("E", "beat", 25)],  # total 105
        [hg.Pick("A", "beat", 20), hg.Pick("A", "trail", 20)],
        [hg.Pick("ZZZ", "beat", 20)],
    ],
)
def test_invalid_allocations_rejected(bad):
    slate = ["A", "B", "C", "D", "E"]
    with pytest.raises(hg.AllocationError) as exc:
        hg.validate_picks(bad, slate)
    assert "SPY" not in str(exc.value)
    assert "S&P 500" in str(exc.value) or "slate" in str(exc.value).lower() or "%" in str(exc.value)


def test_nan_and_non_finite_allocation_rejected():
    bad_float = hg.Pick("A", "beat", 20)
    object.__setattr__(bad_float, "allocation_pct", math.nan)
    with pytest.raises(hg.AllocationError):
        hg.validate_picks([bad_float], ["A"])
    bad_bool = hg.Pick("A", "beat", 20)
    object.__setattr__(bad_bool, "allocation_pct", True)
    with pytest.raises(hg.AllocationError):
        hg.validate_picks([bad_bool], ["A"])


def test_ten_for_one_split_does_not_look_like_minus_ninety():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["AAA"]
    _flat_bench(conn, [day, nxt])
    # As-traded: $100 open on day, 10-for-1 before next open, $10 open after.
    _seed_opens(conn, "AAA", {day: 100.0, nxt: 10.0})
    db.save_split(conn, "AAA", nxt.isoformat(), 10.0, "test")
    conn.commit()
    picks = [hg.Pick("AAA", "beat", 20)]
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=[hg.Pick("AAA", "hold", 20)], slate_tickers=slate, streak=hg.StreakState(),
    )
    assert abs(result.you_attributions[0].stock_return) < 1e-9
    assert abs(result.balances.you - 10_000.0) < 1e-9


def test_nyse_weekend_and_holiday_span():
    # Christmas 2025 was Thursday; next session is Friday Dec 26.
    conn = db.connect(":memory:")
    day = date(2025, 12, 24)
    assert mc.is_trading_day(day)
    nxt = mc.next_trading_day(day)
    assert nxt == date(2025, 12, 26)
    assert date(2025, 12, 25) not in mc.sessions(day, nxt)
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 102.0})
    _seed_opens(conn, "AAA", {day: 50.0, nxt: 51.0})
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(),
        you_picks=[hg.Pick("AAA", "beat", 20)],
        claude_picks=[hg.Pick("AAA", "hold", 20)],
        slate_tickers=["AAA"], streak=hg.StreakState(),
    )
    assert result.next_session == nxt
    assert abs(result.sp500_return - 0.02) < 1e-9


def test_multi_day_compounding_and_streak():
    conn = db.connect(":memory:")
    days = SESSIONS[:4]
    _seed_opens(conn, "SPY", {d: 100.0 + i for i, d in enumerate(days)})
    _seed_opens(conn, "AAA", {d: 100.0 + 2 * i for i, d in enumerate(days)})
    balances = hg.starting_balances()
    streak = hg.StreakState()
    for i in range(len(days) - 1):
        day = days[i]
        result = hg.settle_day(
            conn, session_date=day, balances=balances,
            you_picks=[hg.Pick("AAA", "beat", 20)],
            claude_picks=[hg.Pick("AAA", "hold", 20)],
            slate_tickers=["AAA"], streak=streak,
        )
        balances, streak = result.balances, result.streak
    # Stock outpaces S&P 500 each overnight → streak kept.
    assert streak.current == 3
    assert streak.best == 3
    assert balances.you > balances.sp500


def test_user_facing_strings_say_sp500_never_spy():
    err = hg.AllocationError(
        f"Unallocated remainder tracks the {hg.BENCHMARK_LABEL}; there is no shorting or leverage."
    )
    assert "S&P 500" in str(err)
    assert "SPY" not in str(err)
    assert hg.BENCHMARK_LABEL == "S&P 500"
    # Missing-price path also labels the benchmark for players.
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 100.0})
    with pytest.raises(ValueError) as exc:
        hg.open_to_open_return(conn, "MISSING", day, nxt)
    assert "S&P 500" in str(exc.value)
    assert "SPY" not in str(exc.value)


def test_claude_hold_matches_sp500_slice():
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = ["A", "B", "C", "D", "E"]
    _seed_opens(conn, "SPY", {day: 100.0, nxt: 110.0})
    for t in slate:
        _seed_opens(conn, t, {day: 100.0, nxt: 50.0})
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(),
        you_picks=[hg.Pick(t, "trail", 20) for t in slate],
        claude_picks=hg.default_claude_picks(slate, {t: "hold" for t in slate}),
        slate_tickers=slate, streak=hg.StreakState(),
    )
    assert abs(result.balances.claude - result.balances.sp500) < 1e-9


@pytest.mark.parametrize("picks", [
    [hg.Pick(t, "trail", 20) for t in "ABCDE"],
    [hg.Pick(t, "hold", 20) for t in "ABCDE"],
    [hg.Pick("A", "trail", 35), hg.Pick("B", "trail", 15)],
    [hg.Pick(t, "beat", 0) for t in "ABCDE"],
    [hg.Pick(t, "beat", 20) for t in "ABCDE"],  # stocks that moved exactly with the index
])
def test_index_tie_is_exact_and_does_not_extend_streak(picks):
    conn = db.connect(":memory:")
    day, nxt = SESSIONS[0], SESSIONS[1]
    slate = list("ABCDE")
    for t in ["SPY", *slate]:
        _seed_opens(conn, t, {day: 100.0, nxt: 100.01})  # summing five 0.2 weights overshoots here
    result = hg.settle_day(
        conn, session_date=day, balances=hg.starting_balances(), you_picks=picks,
        claude_picks=_claude_holds(slate), slate_tickers=slate,
        streak=hg.StreakState(current=2, best=2),
    )
    assert result.you_return == result.sp500_return
    assert result.claude_return == result.sp500_return
    assert result.balances.you == result.balances.claude == result.balances.sp500
    assert result.streak.current == 0 and result.streak.best == 2


def test_claude_calls_match_tickers_regardless_of_case_and_spaces():
    picks = hg.default_claude_picks(["aapl", "MSFT", " nvda "], {"aapl": "beat", " msft ": "trail"})
    assert [(p.ticker, p.choice) for p in picks] == [("AAPL", "beat"), ("MSFT", "trail"), ("NVDA", "hold")]


def test_claude_calls_reject_two_spellings_of_one_ticker():
    with pytest.raises(hg.AllocationError):
        hg.default_claude_picks(["AAPL"], {"AAPL": "beat", "aapl": "trail"})
