from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from desk import market_calendar as mc

ET = ZoneInfo("America/New_York")
UTC = timezone.utc


def test_holidays_and_weekends():
    assert not mc.is_trading_day(date(2026, 11, 26))  # Thanksgiving
    assert mc.is_trading_day(date(2026, 11, 27))      # early close day
    assert not mc.is_trading_day(date(2026, 11, 28))  # Saturday
    assert not mc.is_trading_day(date(2026, 12, 25))  # Christmas


def test_open_and_early_close_times():
    assert mc.session_open(date(2026, 11, 24)) == datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    assert mc.session_close(date(2026, 11, 27)) == datetime(2026, 11, 27, 18, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        mc.session_open(date(2026, 11, 26))


def test_last_completed_session():
    assert mc.last_completed_session(datetime(2026, 11, 25, 0, 0, tzinfo=ET)) == date(2026, 11, 24)
    assert mc.last_completed_session(datetime(2026, 11, 27, 0, 0, tzinfo=ET)) == date(2026, 11, 25)
    assert mc.last_completed_session(datetime(2026, 11, 27, 13, 30, tzinfo=ET)) == date(2026, 11, 27)
    assert mc.last_completed_session(datetime(2026, 11, 29, 12, 0, tzinfo=ET)) == date(2026, 11, 27)
    assert mc.last_completed_session(datetime(2026, 11, 24, 15, 0, tzinfo=ET)) == date(2026, 11, 23)
    with pytest.raises(ValueError):
        mc.last_completed_session(datetime(2026, 11, 25, 0, 0))


def test_trading_day_arithmetic():
    assert mc.next_trading_day(date(2026, 11, 25)) == date(2026, 11, 27)
    assert mc.next_trading_day(date(2026, 11, 26)) == date(2026, 11, 27)
    assert mc.add_trading_days(date(2026, 11, 24), 1) == date(2026, 11, 25)
    assert mc.add_trading_days(date(2026, 11, 24), 5) == date(2026, 12, 2)
    assert mc.trading_days_between(date(2026, 11, 23), date(2026, 11, 24)) == 1
    assert mc.trading_days_between(date(2026, 11, 23), date(2026, 11, 25)) == 2
    assert mc.trading_days_between(date(2026, 11, 25), date(2026, 11, 27)) == 1
    assert mc.trading_days_between(date(2026, 11, 25), date(2026, 11, 25)) == 0


def test_sessions_inclusive():
    assert mc.sessions(date(2026, 11, 23), date(2026, 11, 28)) == [
        date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 27)]
