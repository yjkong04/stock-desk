from datetime import date, datetime, timezone

import pytest

from desk import db, portfolio
from tests.helpers import make_proposal, seed_prices

UTC = timezone.utc
BEFORE_OPEN_NOV24 = datetime(2026, 11, 24, 13, 0, tzinfo=UTC)   # 8:00am ET
AFTER_OPEN_NOV24 = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)    # 10:00am ET
BEFORE_OPEN_NOV25 = datetime(2026, 11, 25, 13, 0, tzinfo=UTC)


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    seed_prices(c, "AAA", {date(2026, 11, 24): (50.0, 51.0), date(2026, 11, 25): (60.0, 61.0)})
    seed_prices(c, "SPY", {date(2026, 11, 24): (399.0, 400.0), date(2026, 11, 25): (403.0, 404.0)})
    yield c
    c.close()


def test_starts_all_cash(conn):
    assert portfolio.cash(conn) == 25_000.0
    assert portfolio.positions(conn) == {}


def test_starting_capital_locked_after_first_fill(conn):
    portfolio.set_starting_capital(conn, 10_000)
    assert portfolio.starting_capital(conn) == 10_000
    pid = make_proposal(conn)
    portfolio.decide(conn, pid, approve=True, note=None, now=BEFORE_OPEN_NOV24)
    portfolio.fill_approved(conn, date(2026, 11, 24))
    with pytest.raises(ValueError):
        portfolio.set_starting_capital(conn, 5_000)


def test_decide_only_once(conn):
    pid = make_proposal(conn)
    portfolio.decide(conn, pid, approve=False, note="  too risky ", now=BEFORE_OPEN_NOV24)
    row = conn.execute("SELECT status, decision_note FROM proposals WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "rejected" and row["decision_note"] == "too risky"
    with pytest.raises(ValueError):
        portfolio.decide(conn, pid, approve=True, note=None, now=BEFORE_OPEN_NOV24)


def test_buy_fills_at_open_with_slippage(conn):
    pid = make_proposal(conn, size_pct=0.10)
    portfolio.decide(conn, pid, approve=True, note=None, now=BEFORE_OPEN_NOV24)
    assert len(portfolio.fill_approved(conn, date(2026, 11, 24))) == 1
    fill = conn.execute("SELECT * FROM fills").fetchone()
    assert fill["price"] == pytest.approx(50.0 * 1.0005)
    assert fill["shares"] == pytest.approx(2_500 / (50.0 * 1.0005), abs=1e-5)
    assert portfolio.cash(conn) == pytest.approx(22_500.0, abs=0.01)
    status = conn.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()[0]
    assert status == "filled"


def test_approval_after_open_waits_for_next_open(conn):
    pid = make_proposal(conn)
    portfolio.decide(conn, pid, approve=True, note=None, now=AFTER_OPEN_NOV24)
    assert portfolio.fill_approved(conn, date(2026, 11, 24)) == []
    assert portfolio.fill_approved(conn, date(2026, 11, 25)) != []
    assert conn.execute("SELECT price FROM fills").fetchone()[0] == pytest.approx(60.0 * 1.0005)


def test_sell_is_capped_at_shares_held(conn):
    buy = make_proposal(conn, size_pct=0.10)
    portfolio.decide(conn, buy, approve=True, note=None, now=BEFORE_OPEN_NOV24)
    portfolio.fill_approved(conn, date(2026, 11, 24))
    shares = portfolio.positions(conn)["AAA"]
    sell = make_proposal(conn, action="sell", size_pct=0.50, as_of=date(2026, 11, 24))
    portfolio.decide(conn, sell, approve=True, note=None, now=BEFORE_OPEN_NOV25)
    portfolio.fill_approved(conn, date(2026, 11, 25))
    assert portfolio.positions(conn) == {}
    expected_cash = 25_000 - shares * 50.0 * 1.0005 + shares * 60.0 * 0.9995
    assert portfolio.cash(conn) == pytest.approx(expected_cash, abs=0.01)


def test_sell_without_position_is_unfillable(conn):
    pid = make_proposal(conn, ticker="AAA", action="sell")
    portfolio.decide(conn, pid, approve=True, note=None, now=BEFORE_OPEN_NOV24)
    assert portfolio.fill_approved(conn, date(2026, 11, 24)) == []
    row = conn.execute("SELECT status, rule_adjustment FROM proposals WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "unfillable" and "short" in row["rule_adjustment"]


def test_pending_expires_after_two_trading_days(conn):
    pid = make_proposal(conn, as_of=date(2026, 11, 23))
    assert portfolio.expire_pending(conn, date(2026, 11, 24)) == 0
    assert portfolio.expire_pending(conn, date(2026, 11, 25)) == 1
    assert conn.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()[0] == "expired"


def test_mark_to_market_tracks_spy_from_first_mark(conn):
    first = portfolio.mark_to_market(conn, date(2026, 11, 24))
    assert first == {"date": "2026-11-24", "portfolio_value": 25_000.0, "cash": 25_000.0, "spy_value": 25_000.0}
    second = portfolio.mark_to_market(conn, date(2026, 11, 25))
    assert second is not None
    assert second["spy_value"] == pytest.approx(25_000 * 404 / 400)
    assert conn.execute("SELECT COUNT(*) FROM equity").fetchone()[0] == 2


def test_set_starting_capital_resets_equity_and_spy_base(conn):
    portfolio.mark_to_market(conn, date(2026, 11, 24))
    assert conn.execute("SELECT COUNT(*) FROM equity").fetchone()[0] == 1
    assert db.get_setting(conn, "spy_base_close") is not None
    portfolio.set_starting_capital(conn, 10_000)
    assert conn.execute("SELECT COUNT(*) FROM equity").fetchone()[0] == 0
    assert db.get_setting(conn, "spy_base_close") is None
    assert db.get_setting(conn, "spy_base_date") is None
