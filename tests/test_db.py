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
    assert db.save_research_notes(conn, "aaa", "Thesis v1", NOW, replacing="")
    assert db.get_research_notes(conn, "AAA") == "Thesis v1"
    assert db.save_research_notes(conn, "AAA", "Thesis v2", NOW, replacing="Thesis v1")
    assert db.get_research_notes(conn, "AAA") == "Thesis v2"


def test_research_notes_are_not_replaced_if_they_changed_meanwhile(conn):
    db.save_research_notes(conn, "AAA", "Newer", NOW, replacing="")
    assert not db.save_research_notes(conn, "AAA", "Older draft", NOW, replacing="")
    assert db.get_research_notes(conn, "AAA") == "Newer"


@pytest.mark.parametrize("typed, stored", [("brk.b", "BRK-B"), ("BRK-B", "BRK-B"), ("BF.A", "BF-A"),
                                           ("VOD.L", "VOD.L"), ("SHOP.TO", "SHOP.TO"), ("AAPL", "AAPL")])
def test_following_a_share_class_uses_one_spelling(conn, typed, stored):
    assert db.add_ticker(conn, typed, NOW) == stored


def test_notes_saved_under_a_dotted_ticker_stay_reachable():
    assert db.normalize_ticker("brk.b") == "BRK.B"


def test_one_company_is_followed_once_however_it_is_typed(conn):
    db.add_ticker(conn, "BRK.B", NOW)
    db.add_ticker(conn, "BRK-B", NOW)
    assert db.active_watchlist(conn) == ["BRK-B"]


def test_a_dotted_ticker_from_before_still_counts_as_followed_and_can_be_removed(conn):
    conn.execute("INSERT INTO watchlist (ticker, added_at, active) VALUES ('BRK.B', '2026-01-01', 1)")
    db.add_ticker(conn, "BRK-B", NOW)
    assert db.active_watchlist(conn) == ["BRK.B"]
    db.remove_ticker(conn, "BRK.B")
    assert db.active_watchlist(conn) == []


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


def test_upsert_universe_candidates_inserts_and_preserves_added_at_on_update(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    first = datetime(2026, 1, 1, tzinfo=UTC)
    second = datetime(2026, 1, 8, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple Inc."}], first)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple Inc. (renamed)"}], second)
    row = conn.execute("SELECT * FROM universe_candidates WHERE ticker='AAPL'").fetchone()
    assert row["name"] == "Apple Inc. (renamed)"
    assert row["added_at"] == db.clock.iso(first)  # added_at never changes on re-upsert


def test_universe_candidate_tickers_returns_sorted_list(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "MSFT", "name": "Microsoft"},
                                         {"ticker": "AAPL", "name": "Apple"}], now)
    assert db.universe_candidate_tickers(conn) == ["AAPL", "MSFT"]


def test_upsert_universe_metrics_round_trips_and_overwrites(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    row = {"ticker": "AAPL", "metric_key": "net_margin", "value": 0.25, "category": "profitability",
           "as_of": "2026-09-30", "source": "edgar", "retrieved_at": "2026-12-01T00:00:00+00:00"}
    db.upsert_universe_metrics(conn, [row])
    db.upsert_universe_metrics(conn, [{**row, "value": 0.30}])  # re-fetch with a new value
    got = conn.execute("SELECT value FROM universe_metrics WHERE ticker='AAPL' AND metric_key='net_margin'").fetchone()
    assert got["value"] == 0.30


def test_universe_metrics_wide_omits_missing_metrics_never_fills_zero(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple"},
                                         {"ticker": "MSFT", "name": "Microsoft"}], now)
    db.upsert_universe_metrics(conn, [{"ticker": "AAPL", "metric_key": "net_margin", "value": 0.25,
                                       "category": "profitability", "as_of": "2026-09-30",
                                       "source": "edgar", "retrieved_at": "2026-12-01T00:00:00+00:00"}])
    wide = {row["ticker"]: row for row in db.universe_metrics_wide(conn)}
    assert wide["AAPL"]["net_margin"] == 0.25
    assert "net_margin" not in wide["MSFT"]  # absent, not 0 or None


def test_universe_run_lifecycle_records_tickers(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    run_id = db.create_universe_run(conn, "price", now)
    db.record_universe_ticker(conn, run_id, "AAPL", "ok")
    db.record_universe_ticker(conn, run_id, "XYZ", "failed", "no price data")
    db.finish_universe_run(conn, run_id, "partial", "1 ticker failed", now)
    run = conn.execute("SELECT * FROM universe_runs WHERE id=?", (run_id,)).fetchone()
    assert run["kind"] == "price" and run["status"] == "partial"
    tickers = {r["ticker"]: r["status"] for r in
               conn.execute("SELECT * FROM universe_run_tickers WHERE run_id=?", (run_id,))}
    assert tickers == {"AAPL": "ok", "XYZ": "failed"}


def test_latest_universe_run_filters_by_kind(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert db.latest_universe_run(conn, "price") is None
    price_run = db.create_universe_run(conn, "price", now)
    db.finish_universe_run(conn, price_run, "ok", None, now)
    fund_run = db.create_universe_run(conn, "fundamentals", now)
    db.finish_universe_run(conn, fund_run, "ok", None, now)
    latest_price, latest_fund = db.latest_universe_run(conn, "price"), db.latest_universe_run(conn, "fundamentals")
    assert latest_price is not None and latest_price["id"] == price_run
    assert latest_fund is not None and latest_fund["id"] == fund_run
