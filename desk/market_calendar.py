"""NYSE trading sessions. All returned datetimes are timezone-aware UTC."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, datetime
from functools import lru_cache

import pandas as pd
import pandas_market_calendars as mcal


@lru_cache(maxsize=1)
def _schedule() -> pd.DataFrame:
    sched = mcal.get_calendar("NYSE").schedule(start_date="2015-01-01", end_date="2035-12-31")
    sched.index = [ts.date() for ts in sched.index]
    return sched


@lru_cache(maxsize=1)
def _days() -> list[date]:
    return list(_schedule().index)


def sessions(start: date, end: date) -> list[date]:
    days = _days()
    return days[bisect_left(days, start):bisect_right(days, end)]


def is_trading_day(d: date) -> bool:
    days = _days()
    i = bisect_left(days, d)
    return i < len(days) and days[i] == d


def _at(d: date, column: str) -> datetime:
    if not is_trading_day(d):
        raise ValueError(f"{d} is not a trading day")
    return _schedule().loc[d, column].to_pydatetime()


def session_open(d: date) -> datetime:
    return _at(d, "market_open")


def session_close(d: date) -> datetime:
    return _at(d, "market_close")


def last_completed_session(now: datetime) -> date:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    days = _days()
    i = bisect_right(days, now.date()) - 1
    while i >= 0 and session_close(days[i]) > now:
        i -= 1
    return days[i]


def next_trading_day(d: date) -> date:
    days = _days()
    return days[bisect_right(days, d)]


def add_trading_days(d: date, n: int) -> date:
    if n < 1:
        raise ValueError("n must be at least 1")
    days = _days()
    return days[bisect_right(days, d) + n - 1]


def trading_days_between(a: date, b: date) -> int:
    days = _days()
    return max(0, bisect_right(days, b) - bisect_right(days, a))
