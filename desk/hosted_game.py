"""Hosted daily game settlement (Option A: open → next open).

Separate from the local Streamlit paper portfolio (`desk/portfolio.py`, $25,000 default)
and the approve/reject points game (`desk/game.py`). Players start at $10,000; each pick
defaults to 20% of equity. Beat holds the stock; Trail / Hold / unallocated remainder
track the S&P 500 over the same span. Internally the benchmark series is `config.BENCHMARK`
(SPY); every user-facing string says "S&P 500".
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

from desk import config, db
from desk import market_calendar as mc

STARTING_BALANCE = 10_000.0
DEFAULT_ALLOCATION_PCT = 20
ALLOCATION_MIN_PCT = 0
ALLOCATION_MAX_PCT = 50
ALLOCATION_STEP_PCT = 5
BENCHMARK_LABEL = "S&P 500"

Choice = Literal["beat", "trail", "hold"]


@dataclass(frozen=True)
class Pick:
    """One card on a day's slate: Beat / Trail / Hold plus an allocation percentage (0–50, step 5)."""

    ticker: str
    choice: Choice
    allocation_pct: int = DEFAULT_ALLOCATION_PCT


@dataclass(frozen=True)
class StreakState:
    current: int = 0
    best: int = 0
    last_played_session: date | None = None


@dataclass(frozen=True)
class Balances:
    you: float
    claude: float
    sp500: float


@dataclass(frozen=True)
class PickAttribution:
    """How one pick moved equity versus putting the same weight in the S&P 500."""

    ticker: str
    choice: Choice
    allocation_pct: int
    weight: float
    stock_return: float
    applied_return: float
    sp500_return: float
    excess_return: float
    dollar_vs_sp500: float
    pct_vs_sp500: float


@dataclass(frozen=True)
class DaySettlement:
    session_date: date
    next_session: date
    balances: Balances
    sp500_return: float
    you_return: float
    claude_return: float
    remainder_pct: int
    you_attributions: list[PickAttribution]
    claude_attributions: list[PickAttribution]
    streak: StreakState
    played: bool


class AllocationError(ValueError):
    """Invalid pick allocations. Messages always name the benchmark as S&P 500, never SPY."""


def selection_weight(allocation_pct: int) -> float:
    return allocation_pct / 100.0


def validate_picks(picks: list[Pick], slate_tickers: list[str]) -> None:
    """Strict server-side allocation rules. Raises AllocationError on any violation."""
    slate = [t.strip().upper() for t in slate_tickers]
    slate_set = set(slate)
    seen: set[str] = set()
    total = 0
    for p in picks:
        ticker = p.ticker.strip().upper()
        if ticker not in slate_set:
            raise AllocationError(f"{ticker} is not on today's slate.")
        if ticker in seen:
            raise AllocationError(f"Duplicate ticker on the slate: {ticker}.")
        seen.add(ticker)
        pct = p.allocation_pct
        if not isinstance(pct, int) or isinstance(pct, bool):
            raise AllocationError(
                f"Allocation for {ticker} must be an integer percentage in "
                f"{ALLOCATION_MIN_PCT}–{ALLOCATION_MAX_PCT}% steps of {ALLOCATION_STEP_PCT}."
            )
        if not math.isfinite(float(pct)):
            raise AllocationError(f"Allocation for {ticker} must be a finite percentage.")
        if pct < ALLOCATION_MIN_PCT or pct > ALLOCATION_MAX_PCT:
            raise AllocationError(
                f"Allocation for {ticker} must be between {ALLOCATION_MIN_PCT}% and "
                f"{ALLOCATION_MAX_PCT}% (got {pct}%)."
            )
        if pct % ALLOCATION_STEP_PCT != 0:
            raise AllocationError(
                f"Allocation for {ticker} must be in {ALLOCATION_STEP_PCT}% steps "
                f"(got {pct}%)."
            )
        if p.choice not in ("beat", "trail", "hold"):
            raise AllocationError(f"Choice for {ticker} must be beat, trail, or hold.")
        total += pct
    if total > 100:
        raise AllocationError(
            f"Total allocation is {total}%, which exceeds 100%. "
            f"Unallocated remainder tracks the {BENCHMARK_LABEL}; there is no shorting or leverage."
        )


def open_to_open_return(conn, ticker: str, entry: date, exit_day: date) -> float:
    """Split-adjusted return from the open on `entry` to the open on `exit_day`.

    Prices in the ledger are as-traded; `split_factor` restates the entry share into exit-day
    shares so a 10-for-1 split never looks like a −90% crash.
    """
    bought = db.get_price(conn, ticker, entry, "open")
    sold = db.get_price(conn, ticker, exit_day, "open")
    if bought is None or sold is None:
        raise ValueError(
            f"Missing open price for {ticker} between {entry.isoformat()} and "
            f"{exit_day.isoformat()} (needed to settle against the {BENCHMARK_LABEL})."
        )
    if bought <= 0:
        raise ValueError(f"Non-positive open for {ticker} on {entry.isoformat()}.")
    shares = db.split_factor(db.splits_for(conn, ticker), entry.isoformat(), exit_day.isoformat())
    return sold * shares / bought - 1.0


def sp500_return(conn, entry: date, exit_day: date) -> float:
    """S&P 500 open-to-open return for the settlement span (stored series is SPY)."""
    return open_to_open_return(conn, config.BENCHMARK, entry, exit_day)


def _applied_return(choice: Choice, stock_r: float, bench_r: float) -> float:
    return stock_r if choice == "beat" else bench_r


def _portfolio_return(picks: list[Pick], stock_returns: dict[str, float], bench_r: float) -> tuple[float, int, list[PickAttribution]]:
    """Gross portfolio return and per-pick attribution versus the S&P 500.

    sum(w_i * r_i) + w_remaining * r_sp500 equals r_sp500 + sum(w_i * (r_i - r_sp500)). Summing the
    second form keeps a portfolio that only tracks the index exactly equal to it; adding up weighted
    slices can land a rounding error above and count a tie as a win."""
    allocated = 0
    attributions: list[PickAttribution] = []
    for p in picks:
        ticker = p.ticker.strip().upper()
        w = selection_weight(p.allocation_pct)
        stock_r = stock_returns[ticker]
        applied = _applied_return(p.choice, stock_r, bench_r)
        excess = applied - bench_r
        attributions.append(
            PickAttribution(
                ticker=ticker,
                choice=p.choice,
                allocation_pct=p.allocation_pct,
                weight=w,
                stock_return=stock_r,
                applied_return=applied,
                sp500_return=bench_r,
                excess_return=excess,
                dollar_vs_sp500=0.0,  # filled once equity before the day is known
                pct_vs_sp500=w * excess,
            )
        )
        allocated += p.allocation_pct
    return bench_r + _excess(attributions), 100 - allocated, attributions


def _excess(attributions: list[PickAttribution]) -> float:
    """The portfolio's return over the S&P 500: exactly 0.0 when every slice tracks the index."""
    return math.fsum(a.pct_vs_sp500 for a in attributions)


def _with_dollar_attribution(attributions: list[PickAttribution], equity_before: float) -> list[PickAttribution]:
    return [
        PickAttribution(
            ticker=a.ticker,
            choice=a.choice,
            allocation_pct=a.allocation_pct,
            weight=a.weight,
            stock_return=a.stock_return,
            applied_return=a.applied_return,
            sp500_return=a.sp500_return,
            excess_return=a.excess_return,
            dollar_vs_sp500=equity_before * a.pct_vs_sp500,
            pct_vs_sp500=a.pct_vs_sp500,
        )
        for a in attributions
    ]


def _update_streak(streak: StreakState, *, played: bool, beat_sp500: bool, session: date) -> StreakState:
    if not played:
        return StreakState(current=0, best=streak.best, last_played_session=streak.last_played_session)
    current = streak.current + 1 if beat_sp500 else 0
    return StreakState(
        current=current,
        best=max(streak.best, current),
        last_played_session=session,
    )


def settle_day(
    conn,
    *,
    session_date: date,
    balances: Balances,
    you_picks: list[Pick],
    claude_picks: list[Pick],
    slate_tickers: list[str],
    streak: StreakState,
) -> DaySettlement:
    """Settle one NYSE session: open on `session_date` → open on the next session.

    Unpicked slate cards and any unallocated remainder track the S&P 500. Gross returns only
    (no slippage). Validates player picks against `slate_tickers`.
    """
    if not mc.is_trading_day(session_date):
        raise ValueError(f"{session_date.isoformat()} is not an NYSE session.")
    validate_picks(you_picks, slate_tickers)
    validate_picks(claude_picks, slate_tickers)

    next_session = mc.next_trading_day(session_date)
    bench_r = sp500_return(conn, session_date, next_session)

    needed = {p.ticker.strip().upper() for p in you_picks + claude_picks}
    # Beat needs the stock return; Trail/Hold still need a price so attribution can show it.
    stock_returns = {t: open_to_open_return(conn, t, session_date, next_session) for t in needed}

    you_r, you_rem, you_attr = _portfolio_return(you_picks, stock_returns, bench_r)
    claude_r, _, claude_attr = _portfolio_return(claude_picks, stock_returns, bench_r)

    new_balances = Balances(
        you=balances.you * (1.0 + you_r),
        claude=balances.claude * (1.0 + claude_r),
        sp500=balances.sp500 * (1.0 + bench_r),
    )
    beat = _excess(you_attr) > 0
    new_streak = _update_streak(streak, played=True, beat_sp500=beat, session=session_date)
    return DaySettlement(
        session_date=session_date,
        next_session=next_session,
        balances=new_balances,
        sp500_return=bench_r,
        you_return=you_r,
        claude_return=claude_r,
        remainder_pct=you_rem,
        you_attributions=_with_dollar_attribution(you_attr, balances.you),
        claude_attributions=_with_dollar_attribution(claude_attr, balances.claude),
        streak=new_streak,
        played=True,
    )


def missed_day(
    conn,
    *,
    session_date: date,
    balances: Balances,
    streak: StreakState,
) -> DaySettlement:
    """A missed session tracks 100% the S&P 500 (never cash) and resets the current streak."""
    if not mc.is_trading_day(session_date):
        raise ValueError(f"{session_date.isoformat()} is not an NYSE session.")
    next_session = mc.next_trading_day(session_date)
    bench_r = sp500_return(conn, session_date, next_session)
    new_balances = Balances(
        you=balances.you * (1.0 + bench_r),
        claude=balances.claude * (1.0 + bench_r),
        sp500=balances.sp500 * (1.0 + bench_r),
    )
    return DaySettlement(
        session_date=session_date,
        next_session=next_session,
        balances=new_balances,
        sp500_return=bench_r,
        you_return=bench_r,
        claude_return=bench_r,
        remainder_pct=100,
        you_attributions=[],
        claude_attributions=[],
        streak=_update_streak(streak, played=False, beat_sp500=False, session=session_date),
        played=False,
    )


def starting_balances() -> Balances:
    return Balances(you=STARTING_BALANCE, claude=STARTING_BALANCE, sp500=STARTING_BALANCE)


def default_claude_picks(slate_tickers: list[str], calls: dict[str, Choice]) -> list[Pick]:
    """Claude uses the default 20% on every card. Missing calls default to hold (= S&P 500)."""
    by_ticker: dict[str, Choice] = {}
    for key, choice in calls.items():
        ticker = key.strip().upper()
        if ticker in by_ticker:
            raise AllocationError(f"Duplicate Claude call for {ticker}.")
        by_ticker[ticker] = choice
    out: list[Pick] = []
    for t in slate_tickers:
        ticker = t.strip().upper()
        out.append(Pick(ticker=ticker, choice=by_ticker.get(ticker, "hold"),
                        allocation_pct=DEFAULT_ALLOCATION_PCT))
    return out
