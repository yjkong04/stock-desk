"""Splits through the ledger, the scorecard and whole nightly runs, including an older database."""
import sqlite3
from datetime import date, datetime, timezone

import pytest

from desk import db, portfolio, scorecard
from desk import market_calendar as mc
from tests.helpers import FakeYahoo, make_proposal, seed_prices
from tests.test_nightly import Env

UTC = timezone.utc
D20, D23, D24, D25, D27, D30 = (date(2026, 11, 20), date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25),
                                date(2026, 11, 27), date(2026, 11, 30))
BUY_PRICE = 100.0 * 1.0005


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    seed_prices(c, "SPY", {d: (400.0, 400.0) for d in mc.sessions(D20, date(2026, 12, 4))})
    yield c
    c.close()


def _split(conn, ticker, ex_date, ratio):
    db.save_split(conn, ticker, ex_date.isoformat(), ratio, "test")
    conn.commit()


def _mark(conn, day) -> dict:
    row = portfolio.mark_to_market(conn, day)
    assert row is not None
    return row


def _trade(conn, day, action="buy", size_pct=0.1, ticker="AAA"):
    pid = make_proposal(conn, ticker, action, size_pct, as_of=mc.sessions(date(2026, 11, 1), day)[-2])
    portfolio.decide(conn, pid, approve=True, note=None, now=datetime(day.year, day.month, day.day, 13, tzinfo=UTC))
    assert portfolio.fill_approved(conn, day)
    return pid


@pytest.mark.parametrize("ratio", [10.0, 0.05])
def test_position_value_and_cost_survive_a_split(conn, ratio):
    seed_prices(conn, "AAA", {D23: (100.0, 100.0), D24: (100 / ratio, 100 / ratio)})
    _trade(conn, D23)
    before = _mark(conn, D23)
    fills_before = [tuple(r) for r in conn.execute("SELECT * FROM fills")]
    shares, cost = portfolio.positions(conn)["AAA"], portfolio.cost_basis(conn)["AAA"]
    assert cost == pytest.approx(shares * BUY_PRICE)

    _split(conn, "AAA", D24, ratio)
    after = _mark(conn, D24)
    assert after["portfolio_value"] == pytest.approx(before["portfolio_value"])
    assert after["cash"] == before["cash"]
    assert portfolio.positions(conn, D24)["AAA"] == pytest.approx(shares * ratio)
    assert portfolio.positions(conn, D23)["AAA"] == pytest.approx(shares)  # the past is unchanged
    assert portfolio.cost_basis(conn)["AAA"] == pytest.approx(cost)
    assert [tuple(r) for r in conn.execute("SELECT * FROM fills")] == fills_before


def test_buy_approved_before_the_split_fills_in_new_shares(conn):
    seed_prices(conn, "AAA", {D23: (100.0, 100.0), D24: (10.0, 10.0)})
    _split(conn, "AAA", D24, 10.0)
    _trade(conn, D24)  # filled on the ex-date, so the split must not multiply it
    assert portfolio.positions(conn)["AAA"] == pytest.approx(2500 / 10.005, abs=1e-5)
    assert _mark(conn, D24)["portfolio_value"] == pytest.approx(25_000, abs=2)


def test_position_limit_is_checked_in_new_shares(conn):
    seed_prices(conn, "AAA", {D23: (100.0, 100.0), D24: (10.0, 10.0)})
    _trade(conn, D23, size_pct=0.15)
    _split(conn, "AAA", D24, 10.0)
    _trade(conn, D24, size_pct=0.15)  # only 5% of room left under the 20% limit
    value = portfolio.positions(conn)["AAA"] * 10
    assert value == pytest.approx(0.20 * 25_000, abs=5)


@pytest.mark.parametrize("ratio", [10.0, 0.05, 1.5])
def test_selling_everything_after_a_split_leaves_nothing(conn, ratio):
    seed_prices(conn, "AAA", {D23: (100.0, 100.0), D24: (100 / ratio, 100 / ratio)})
    _trade(conn, D23)
    _split(conn, "AAA", D24, ratio)
    _trade(conn, D24, "sell", size_pct=1.0)
    assert portfolio.positions(conn) == {} and portfolio.cost_basis(conn) == {}
    assert portfolio.cash(conn) == pytest.approx(25_000, abs=3)  # only slippage is lost


def test_average_cost_across_buy_split_buy_partial_sell(conn):
    seed_prices(conn, "AAA", {D23: (100.0, 100.0)})
    pid = make_proposal(conn)
    conn.executemany("INSERT INTO fills (proposal_id, ticker, side, shares, price, filled_on) VALUES (?,'AAA',?,?,?,?)",
                     [(pid, "buy", 10, 100.0, "2026-11-23"),   # becomes 20 shares costing $1,000
                      (pid, "buy", 20, 70.0, "2026-11-24"),    # 40 shares costing $2,400
                      (pid, "sell", 10, 90.0, "2026-11-25")])  # sells a quarter
    _split(conn, "AAA", D24, 2.0)
    assert portfolio.positions(conn) == {"AAA": 30}
    assert portfolio.cost_basis(conn)["AAA"] == pytest.approx(1800)
    assert portfolio.cash(conn) == pytest.approx(25_000 - 1000 - 1400 + 900)


def test_spy_split_does_not_distort_the_benchmark(conn):
    portfolio.mark_to_market(conn, D23)
    seed_prices(conn, "SPY", {D24: (202.0, 202.0)})
    _split(conn, "SPY", D24, 2.0)
    assert _mark(conn, D24)["spy_value"] == pytest.approx(25_000 * 1.01)


# Call made on Nov 23: entry is the open on Nov 24, and the 1-week target is Dec 2.
@pytest.mark.parametrize("ex_date, entry_price, exit_price", [
    (D24, 10.0, 11.0),                  # split on the entry day: both prices are already in new shares
    (D27, 100.0, 11.0),                 # between entry and target
    (date(2026, 12, 2), 100.0, 11.0),   # on the target day
    (date(2026, 12, 3), 100.0, 110.0),  # after the target: irrelevant
])
@pytest.mark.parametrize("splits_ticker", ["AAA", "SPY"])
def test_calls_are_scored_through_splits(conn, ex_date, entry_price, exit_price, splits_ticker):
    entry, target = D24, date(2026, 12, 2)
    other = "SPY" if splits_ticker == "AAA" else "AAA"
    seed_prices(conn, splits_ticker, {entry: (entry_price, entry_price), target: (exit_price, exit_price)})
    seed_prices(conn, other, {entry: (400.0, 400.0), target: (400.0, 400.0)})
    _split(conn, splits_ticker, ex_date, 10.0)
    make_proposal(conn, "AAA")
    assert scorecard.update_outcomes(conn, target) == 1
    o = conn.execute("SELECT * FROM outcomes").fetchone()
    got = {"AAA": o["ticker_return"], "SPY": o["spy_return"]}
    assert got == pytest.approx({splits_ticker: 0.10, other: 0.0})


# --- whole nights -----------------------------------------------------------

def _night(env, yahoo, day, hour=5):
    """Run on the calendar day after `day`; at 10am the provider already knows about that morning's split."""
    morning = date.fromordinal(day.toordinal() + 1)
    now = datetime(morning.year, morning.month, morning.day, hour, tzinfo=UTC)
    provider_day = morning if hour >= 14 else day
    return env.run(now, prices=lambda t, s, e: yahoo(t, s, e, today=provider_day))


def _snapshot(c):
    ledger = {t: [tuple(r) for r in c.execute(f"SELECT * FROM {t}")] for t in ("fills", "equity", "outcomes", "splits")}
    # adj_close is the provider's own adjusted figure, so it does change once a split is known.
    ledger["prices"] = [tuple(r) for r in c.execute("SELECT ticker, date, open, close FROM prices")]
    return ledger


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _approve_all(env, day):
    c = env.conn()
    for r in c.execute("SELECT id FROM proposals WHERE status='pending'").fetchall():
        portfolio.decide(c, r["id"], approve=True, note=None, now=datetime(day.year, day.month, day.day, 13, tzinfo=UTC))
    c.close()


@pytest.mark.parametrize("ratio", [10.0, 0.05])
def test_nightly_runs_through_a_split(env, ratio):
    yahoo = FakeYahoo({"AAA": 100.0, "SPY": 400.0}, {"AAA": {D27: ratio}})
    assert _night(env, yahoo, D24) == "ok"
    _approve_all(env, D25)
    for day in (D25, D27, D30):
        assert _night(env, yahoo, day) == "ok"
    c = env.conn()
    values = [r[0] for r in c.execute("SELECT portfolio_value FROM equity ORDER BY date")]
    assert values == pytest.approx([25_000] * 4, abs=2)
    bought = c.execute("SELECT shares FROM fills").fetchone()[0]
    assert portfolio.positions(c)["AAA"] == pytest.approx(bought * ratio)
    notes = [r[0] or "" for r in c.execute("SELECT notes FROM runs ORDER BY id")]
    assert "Stock split recorded: AAA" in notes[2] and "split" not in notes[3]


def test_rerunning_a_night_does_not_apply_a_split_twice(env):
    yahoo = FakeYahoo({"AAA": 100.0, "SPY": 400.0}, {"AAA": {D27: 10.0}})
    _night(env, yahoo, D24)
    _approve_all(env, D25)
    _night(env, yahoo, D25)
    _night(env, yahoo, D27)
    c = env.conn()
    before = _snapshot(c)
    c.execute("UPDATE run_tickers SET status='failed'")  # forces a full rerun of the same night
    c.commit()
    assert _night(env, yahoo, D27) == "ok"
    assert _snapshot(c) == before


def test_ten_am_retry_on_the_morning_of_a_split(env):
    """The midnight run was missed, so the trade fills at 10am, after the provider restated everything."""
    yahoo = FakeYahoo({"AAA": 100.0, "SPY": 400.0}, {"AAA": {D25: 10.0}})
    _night(env, yahoo, D23)
    _approve_all(env, D24)
    assert _night(env, yahoo, D24, hour=15) == "ok"
    c = env.conn()
    assert c.execute("SELECT price FROM fills").fetchone()[0] == pytest.approx(BUY_PRICE)
    shares = portfolio.positions(c, D24)["AAA"]
    assert _night(env, yahoo, D25) == "ok"
    assert portfolio.positions(c, D25)["AAA"] == pytest.approx(shares * 10)
    assert c.execute("SELECT portfolio_value FROM equity ORDER BY date DESC").fetchone()[0] == pytest.approx(25_000, abs=2)


def test_older_database_is_repaired_on_the_first_run(env):
    """A database written before splits were handled: a 10-for-1 split on Nov 24 crashed the portfolio
    value, spoiled a score, and left prices half restated."""
    env.db_path.unlink()
    raw = sqlite3.connect(env.db_path)
    old_schema = db.SCHEMA[:db.SCHEMA.index("CREATE TABLE IF NOT EXISTS splits")] + \
        db.SCHEMA[db.SCHEMA.index("CREATE TABLE IF NOT EXISTS equity"):]
    raw.executescript(old_schema)
    raw.close()

    c = env.conn()  # connecting upgrades it
    assert db.splits_for(c, "AAA") == {} and db.split_checked_through(c, "AAA") is None
    db.add_ticker(c, "AAA", datetime(2026, 9, 1, tzinfo=UTC))
    buy_day, first = date(2026, 10, 1), date(2026, 9, 1)
    pid = make_proposal(c, "AAA", as_of=date(2026, 9, 30))
    c.execute("UPDATE proposals SET status='filled' WHERE id=?", (pid,))
    c.execute("INSERT INTO fills (proposal_id, ticker, side, shares, price, filled_on) VALUES (?, 'AAA','buy',50,100,?)",
              (pid, buy_day.isoformat()))
    # What the old code left behind after a few missed nights: Nov 2 onwards restated to $10 (further back
    # than a normal night fetches), everything before still at $100.
    seed_prices(c, "AAA", {d: ((10.0, 10.0) if d >= date(2026, 11, 2) else (100.0, 100.0)) for d in mc.sessions(first, D24)})
    seed_prices(c, "SPY", {d: (400.0, 400.0) for d in mc.sessions(first, D24)})
    db.set_setting(c, "spy_base_close", "400.0")
    db.set_setting(c, "spy_base_date", buy_day.isoformat())
    for d in mc.sessions(buy_day, D24):
        c.execute("INSERT INTO equity VALUES (?, ?, 20000, 25000)", (d.isoformat(), 25_000 if d < D24 else 20_500))
    c.execute("INSERT INTO outcomes VALUES (?, '1m', -0.9, 0.0, ?)", (pid, D24.isoformat()))
    c.commit()
    fills = [tuple(r) for r in c.execute("SELECT * FROM fills")]

    # The next night, on the new code.
    yahoo = FakeYahoo({"AAA": 100.0, "SPY": 400.0}, {"AAA": {D24: 10.0}})
    assert _night(env, yahoo, D25) == "ok"

    closes = {r["date"]: r["close"] for r in c.execute("SELECT date, close FROM prices WHERE ticker='AAA'")}
    assert {round(v, 6) for d, v in closes.items() if d < "2026-11-24"} == {100.0}
    assert {round(v, 6) for d, v in closes.items() if d >= "2026-11-24"} == {10.0}
    assert {round(r[0], 2) for r in c.execute("SELECT portfolio_value FROM equity")} == {25_000.0}
    assert c.execute("SELECT ticker_return FROM outcomes WHERE horizon='1m'").fetchone()[0] == pytest.approx(0)
    assert [tuple(r) for r in c.execute("SELECT * FROM fills")] == fills
    assert portfolio.positions(c) == pytest.approx({"AAA": 500})
    notes = c.execute("SELECT notes FROM runs ORDER BY id DESC").fetchone()[0]
    assert "Recalculated for stock splits: 1 daily value, 1 call score" in notes


def test_split_listed_a_day_late_is_corrected(env):
    yahoo = FakeYahoo({"AAA": 100.0, "SPY": 400.0}, {"AAA": {D27: 10.0}})
    _night(env, yahoo, D24)
    _approve_all(env, D25)
    _night(env, yahoo, D25)

    def not_listed(tickers, start, end):  # new prices for Nov 27, old ones untouched, no split listed
        rows, _ = yahoo(tickers, start, end, today=D27)
        return [{**r, "split_ratio": None, **({"open": 100.0, "close": 100.0} if r["ticker"] == "AAA"
                                              and r["date"] < "2026-11-27" else {})} for r in rows], []

    env.run(datetime(2026, 11, 28, 5, tzinfo=UTC), prices=not_listed)
    c = env.conn()
    wrong = c.execute("SELECT portfolio_value FROM equity WHERE date='2026-11-27'").fetchone()[0]
    assert wrong < 23_000
    _night(env, yahoo, D30)
    values = [r[0] for r in c.execute("SELECT portfolio_value FROM equity ORDER BY date")]
    assert values == pytest.approx([25_000] * 4, abs=2)
