from datetime import date, datetime, timezone

import pytest

from desk import db
from tests.helpers import seed_prices

UTC = timezone.utc
NOW = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def test_schema_creates_all_tables(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {
        "watchlist", "runs", "run_tickers", "summaries", "proposals", "fills",
        "prices", "equity", "outcomes", "macro", "digests", "settings",
    } <= names


def test_research_notes_roundtrip(conn):
    assert db.get_research_notes(conn, "AAA") == ""
    db.save_research_notes(conn, "aaa", "Thesis v1", NOW)
    assert db.get_research_notes(conn, "AAA") == "Thesis v1"
    db.save_research_notes(conn, "AAA", "Thesis v2", NOW)
    assert db.get_research_notes(conn, "AAA") == "Thesis v2"


def test_settings_roundtrip(conn):
    assert db.get_setting(conn, "x") is None
    assert db.get_setting(conn, "x", "d") == "d"
    db.set_setting(conn, "x", "1")
    db.set_setting(conn, "x", "2")
    assert db.get_setting(conn, "x") == "2"


def test_prices_upsert_and_lookup(conn):
    seed_prices(conn, "AAA", {date(2026, 11, 23): (10, 11), date(2026, 11, 24): (12, 13)})
    seed_prices(conn, "AAA", {date(2026, 11, 24): (12, 14)})
    assert db.get_price(conn, "AAA", date(2026, 11, 24), "close") == 14
    assert db.get_price(conn, "AAA", date(2026, 11, 24), "open") == 12
    assert db.get_price(conn, "AAA", date(2026, 11, 25), "open") is None
    with pytest.raises(ValueError):
        db.get_price(conn, "AAA", date(2026, 11, 24), "high")
    assert db.latest_close_on_or_before(conn, "AAA", date(2026, 11, 30)) == 14
    assert db.latest_close_on_or_before(conn, "AAA", date(2026, 11, 1)) is None
    assert db.last_price_date(conn, "AAA") == date(2026, 11, 24)
    assert db.last_price_date(conn, "ZZZ") is None
    assert db.recent_closes(conn, "AAA", date(2026, 11, 24), 5) == [
        {"date": "2026-11-23", "close": 11.0},
        {"date": "2026-11-24", "close": 14.0},
    ]


def test_prices_adj_close_defaults_to_none_and_round_trips(conn):
    db.upsert_prices(conn, [{"ticker": "AAA", "date": "2026-11-23", "open": 10.0, "close": 11.0, "source": "test"}])
    assert db.get_price(conn, "AAA", date(2026, 11, 23), "adj_close") is None

    db.upsert_prices(conn, [{"ticker": "AAA", "date": "2026-11-23", "open": 10.0, "close": 11.0,
                             "adj_close": 10.8, "source": "test"}])
    assert db.get_price(conn, "AAA", date(2026, 11, 23), "adj_close") == 10.8


def test_watchlist_add_validate_limit(conn):
    assert db.add_ticker(conn, " aapl ", NOW) == "AAPL"
    assert db.add_ticker(conn, "AAPL", NOW) == "AAPL"
    assert db.active_watchlist(conn) == ["AAPL"]
    with pytest.raises(ValueError):
        db.add_ticker(conn, "AA PL!", NOW)
    db.remove_ticker(conn, "AAPL")
    assert db.active_watchlist(conn) == []
    db.add_ticker(conn, "AAPL", NOW)
    assert db.active_watchlist(conn) == ["AAPL"]
    for i in range(24):
        db.add_ticker(conn, f"T{i}", NOW)
    with pytest.raises(ValueError, match="full"):
        db.add_ticker(conn, "ONEMORE", NOW)


def test_runs_lifecycle(conn):
    day = date(2026, 11, 24)
    assert db.latest_run(conn) is None
    rid = db.create_run(conn, day, "nightly", NOW)
    db.record_ticker(conn, rid, "AAA", "ok")
    db.record_ticker(conn, rid, "BBB", "failed", "ClaudeError: limit")
    assert db.tickers_done(conn, day) == {"AAA"}
    assert db.failed_count(conn, rid) == 1
    assert len(db.runs_for(conn, day)) == 1
    assert db.last_ok_date(conn, before=date(2026, 11, 25)) is None
    db.finish_run(conn, rid, "partial", "note", NOW)
    run = db.latest_run(conn)
    assert run is not None
    assert run["status"] == "partial" and run["notes"] == "note" and run["finished_at"]
    assert db.last_ok_date(conn, before=date(2026, 11, 25)) == day
    assert db.last_ok_date(conn, before=day) is None


def test_summaries_digest_pending(conn):
    day = date(2026, 11, 24)
    rid = db.create_run(conn, day, "nightly", NOW)
    db.save_summary(conn, rid, "AAA", date(2026, 11, 23), '{"summary": "old"}')
    db.save_summary(conn, rid, "AAA", day, '{"summary": "new"}')
    assert db.recent_summaries(conn, "AAA", 3) == ["old", "new"]
    assert db.summaries_for_day(conn, day) == {"AAA": "new"}
    db.save_digest(conn, rid, day, "digest")
    digest = db.latest_digest(conn)
    assert digest is not None and digest["text"] == "digest"
    assert db.count_pending(conn) == 0


def test_macro(conn):
    db.upsert_macro(conn, [
        {"series_id": "DGS10", "date": "2026-11-23", "value": 4.1},
        {"series_id": "DGS10", "date": "2026-11-24", "value": 4.2},
    ])
    assert db.latest_macro(conn) == {"DGS10": {"date": "2026-11-24", "value": 4.2, "previous": 4.1}}


def test_tickers_needing_outcomes(conn):
    from tests.helpers import make_proposal
    pid = make_proposal(conn, "AAA")
    assert db.tickers_needing_outcomes(conn) == ["AAA"]
    conn.execute("INSERT INTO outcomes (proposal_id, horizon, ticker_return, spy_return, measured_on) "
                 "VALUES (?, '3m', 0.1, 0.05, '2027-02-23')", (pid,))
    conn.commit()
    assert db.tickers_needing_outcomes(conn) == []
