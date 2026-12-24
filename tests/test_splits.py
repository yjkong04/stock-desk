"""Splits in the price store. FakeYahoo restates history after a split, as the real one does."""
from datetime import date

import pytest

from desk import db, signals, splits
from desk import market_calendar as mc
from tests.helpers import FakeYahoo, seed_prices

D20, D23, D24, D25, D27 = (date(2026, 11, d) for d in (20, 23, 24, 25, 27))


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def _closes(conn, ticker="AAA"):
    return {r["date"]: r["close"] for r in conn.execute("SELECT date, close FROM prices WHERE ticker=?", (ticker,))}


@pytest.mark.parametrize("ratio, text", [(10.0, "10-for-1"), (0.05, "1-for-20"), (1.5, "3-for-2"), (1 / 3, "1-for-3")])
def test_describe(ratio, text):
    assert splits.describe(ratio) == text


@pytest.mark.parametrize("ratio", [10.0, 2.0, 1.5, 0.05])
def test_prices_are_stored_as_traded(conn, ratio):
    yahoo = FakeYahoo({"AAA": 1000.0}, {"AAA": {D24: ratio}})
    rows, _ = yahoo(["AAA"], D20, D25, today=D25)
    assert rows[0]["close"] == pytest.approx(1000 / ratio)  # what the provider serves
    splits.store_prices(conn, rows, D25)
    assert _closes(conn) == pytest.approx({"2026-11-20": 1000, "2026-11-23": 1000,
                                           "2026-11-24": 1000 / ratio, "2026-11-25": 1000 / ratio})
    assert db.splits_for(conn, "AAA") == {"2026-11-24": ratio}


def test_storing_the_same_night_twice_changes_nothing(conn):
    rows, _ = FakeYahoo({"AAA": 1000.0}, {"AAA": {D24: 10.0}})(["AAA"], D20, D25, today=D25)
    assert splits.store_prices(conn, rows, D25) == ["Stock split recorded: AAA 10-for-1 on 2026-11-24"]
    first = _closes(conn)
    assert splits.store_prices(conn, rows, D25) == []
    assert _closes(conn) == first and len(db.splits_for(conn, "AAA")) == 1


def test_two_splits_compound(conn):
    rows, _ = FakeYahoo({"AAA": 1000.0}, {"AAA": {D23: 2.0, D25: 5.0}})(["AAA"], D20, D25, today=D25)
    splits.store_prices(conn, rows, D25)
    assert list(_closes(conn).values()) == pytest.approx([1000, 500, 500, 100])
    known = db.splits_for(conn, "AAA")
    assert db.split_factor(known, "2026-11-20", "2026-11-25") == 10
    assert db.split_factor(known, "2026-11-23", "2026-11-25") == 5  # held after the first split took effect
    assert db.split_factor(known, "2026-11-20", "2026-11-24") == 2


def test_listed_split_whose_old_prices_were_not_restated(conn):
    rows = [{"ticker": "AAA", "date": d, "open": p, "close": p, "split_ratio": s, "source": "test"}
            for d, p, s in (("2026-11-23", 1000.0, None), ("2026-11-24", 101.0, 10.0))]
    splits.store_prices(conn, rows, D24)
    assert _closes(conn) == {"2026-11-23": 1000.0, "2026-11-24": 101.0}


def test_split_this_morning_does_not_distort_yesterdays_price(conn):
    """The 10am retry: `day` is yesterday, but the provider has already restated it."""
    yahoo = FakeYahoo({"AAA": 1000.0}, {"AAA": {D25: 10.0}})
    rows, _ = yahoo(["AAA"], D20, D25, today=D25)
    splits.store_prices(conn, rows, D24)
    assert _closes(conn)["2026-11-24"] == pytest.approx(1000)
    assert "2026-11-25" not in _closes(conn)  # an unfinished session is never stored


def test_restated_prices_without_a_listed_split_are_refused_until_it_is_listed(conn):
    yahoo = FakeYahoo({"AAA": 1000.0}, {})
    splits.store_prices(conn, yahoo(["AAA"], D20, D24, today=D24)[0], D24)
    yahoo.splits = {"AAA": {D25: 10.0}}
    rows, _ = yahoo(["AAA"], D20, D25, today=D25)
    unlisted = [{**r, "split_ratio": None} for r in rows]
    notes = splits.store_prices(conn, unlisted, D25)
    assert len(notes) == 1 and "AAA prices ignored" in notes[0] and "0.1x" in notes[0]
    assert db.get_price(conn, "AAA", D25, "close") is None
    assert db.get_price(conn, "AAA", D24, "close") == 1000
    # Listed on the next try.
    splits.store_prices(conn, rows, D25)
    assert db.get_price(conn, "AAA", D25, "close") == pytest.approx(100)
    assert db.get_price(conn, "AAA", D24, "close") == pytest.approx(1000)


def _unlisted(rows):
    return [{**r, "split_ratio": None} for r in rows]


def test_split_priced_in_before_the_first_check_is_repaired_once_listed(conn):
    """A new ticker arrives already restated, with the split not listed yet, so nothing looks wrong."""
    start = date(2026, 10, 1)
    yahoo = FakeYahoo({"AAA": 1000.0}, {"AAA": {D25: 10.0}})
    splits.store_prices(conn, _unlisted(yahoo(["AAA"], start, D25, today=D25)[0]), D25)
    assert db.get_price(conn, "AAA", start, "close") == pytest.approx(100)  # can't be known to be wrong yet
    splits.store_prices(conn, yahoo(["AAA"], D20, D27, today=D27)[0], D27)
    assert db.split_checked_through(conn, "AAA") is None  # so the next run fetches the whole history
    splits.store_prices(conn, yahoo(["AAA"], start, D27, today=D27)[0], D27)
    assert db.get_price(conn, "AAA", start, "close") == pytest.approx(1000)
    assert db.split_checked_through(conn, "AAA") == D27


@pytest.mark.parametrize("source", ["yahoo", "stooq"])
def test_unlisted_restatement_is_refused_for_a_never_checked_ticker(conn, source):
    seed_prices(conn, "AAA", {d: (1000.0, 1000.0) for d in mc.sessions(D20, D24)})
    rows = _unlisted(FakeYahoo({"AAA": 1000.0}, {"AAA": {D25: 10.0}})(["AAA"], D20, D25, today=D25)[0])
    if source == "stooq":
        rows = [{k: v for k, v in r.items() if k != "split_ratio"} for r in rows]
    assert "AAA prices ignored" in splits.store_prices(conn, rows, D25)[0]
    assert _closes(conn) == {"2026-11-20": 1000, "2026-11-23": 1000, "2026-11-24": 1000}


def test_provider_without_split_data_uses_known_splits_and_stays_unchecked(conn):
    splits.store_prices(conn, FakeYahoo({"AAA": 1000.0}, {"AAA": {D24: 10.0}})(["AAA"], D20, D24, today=D24)[0], D24)
    stooq = [{"ticker": "AAA", "date": d.isoformat(), "open": 100.0, "close": 100.0, "source": "stooq"}
             for d in mc.sessions(D20, D25)]
    assert splits.store_prices(conn, stooq, D25) == []
    assert list(_closes(conn).values()) == pytest.approx([1000, 1000, 100, 100])
    assert db.split_checked_through(conn, "AAA") == D24


def test_recent_closes_and_signals_see_no_crash(conn):
    start = date(2026, 9, 1)
    rows, _ = FakeYahoo({"AAA": 1000.0}, {"AAA": {D24: 10.0}})(["AAA"], start, D27, today=D27)
    splits.store_prices(conn, rows, D27)
    assert {round(c["close"], 6) for c in db.recent_closes(conn, "AAA", D27, 60)} == {100}
    assert {round(c["close"], 6) for c in db.recent_closes(conn, "AAA", D23, 60)} == {1000}
    sig = signals.compute_for_ticker(conn, "AAA", D27)
    assert sig is not None and sig["drawdown_from_recent_high"] == 0
    # No price on the split day itself: the older close is restated.
    conn.execute("DELETE FROM prices WHERE date>='2026-11-24'")
    assert db.latest_close_on_or_before(conn, "AAA", D24) == pytest.approx(100)
    assert db.latest_close_on_or_before(conn, "AAA", D23) == pytest.approx(1000)


def test_split_whose_date_is_corrected_is_not_counted_twice(conn):
    """First seen a day late (its own day had no price yet), then listed on the right day."""
    right, _ = FakeYahoo({"AAA": 1000.0}, {"AAA": {D24: 10.0}})(["AAA"], D20, D25, today=D25)
    late = [{**r, "split_ratio": 10.0 if r["date"] == "2026-11-25" else None}
            for r in right if r["date"] != "2026-11-24"]
    splits.store_prices(conn, late, D25)
    assert db.splits_for(conn, "AAA") == {"2026-11-25": 10.0}
    notes = splits.store_prices(conn, right, D25)
    assert db.splits_for(conn, "AAA") == {"2026-11-24": 10.0}
    assert "moved from 2026-11-25" in " ".join(notes)
    assert list(_closes(conn).values()) == pytest.approx([1000, 1000, 100, 100])


def test_known_split_outside_the_fetched_days_is_kept(conn):
    splits.store_prices(conn, FakeYahoo({"AAA": 1000.0}, {"AAA": {D23: 2.0}})(["AAA"], D20, D23, today=D23)[0], D23)
    yahoo = FakeYahoo({"AAA": 1000.0}, {"AAA": {D23: 2.0, D25: 2.0}})
    splits.store_prices(conn, yahoo(["AAA"], D24, D25, today=D25)[0], D25)
    assert db.splits_for(conn, "AAA") == {"2026-11-23": 2.0, "2026-11-25": 2.0}


def test_repair_that_misses_the_oldest_days_is_tried_again(conn):
    start = date(2026, 10, 1)
    yahoo = FakeYahoo({"AAA": 1000.0}, {"AAA": {D25: 10.0}})
    splits.store_prices(conn, _unlisted(yahoo(["AAA"], start, D25, today=D25)[0]), D25)
    for _ in range(2):  # listed, then a repair run that comes back short
        splits.store_prices(conn, yahoo(["AAA"], D20, D27, today=D27)[0], D27)
        assert db.split_checked_through(conn, "AAA") is None


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_impossible_prices_are_dropped_not_fatal(conn, bad):
    rows, _ = FakeYahoo({"AAA": 1000.0, "BBB": 50.0}, {"AAA": {D25: 10.0}})(["AAA", "BBB"], D20, D25, today=D25)
    rows[2]["close"] = bad  # AAA on Nov 24, the last day before its split
    notes = splits.store_prices(conn, rows, D25)
    assert "AAA: 1 day with an impossible price ignored" in notes
    assert list(_closes(conn)) == ["2026-11-20", "2026-11-23", "2026-11-25"]
    assert len(_closes(conn, "BBB")) == 4
