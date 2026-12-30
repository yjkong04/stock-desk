from datetime import datetime, timezone

import pytest

import nightly
from desk import analyst, db
from desk import market_calendar as mc
from desk.fetch.bundle import TickerData

UTC = timezone.utc
MIDNIGHT_WED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)   # 12:00am ET, analyzes Tue Nov 24
TEN_AM_WED = datetime(2026, 11, 25, 15, 0, tzinfo=UTC)    # 10:00am ET retry
URL = "https://news.example/1"


def fake_prices(tickers, start, end):
    rows = []
    for d in mc.sessions(start, end):
        for t in tickers:
            base = 400.0 if t == "SPY" else 100.0
            rows.append({"ticker": t, "date": d.isoformat(), "open": base, "close": base + 1, "source": "test"})
    return rows, []


def good_analysis(ticker, data, port, past, missing, url=URL):
    return analyst.TickerAnalysis(summary=f"{ticker} looks fine.", action="buy", size_pct=0.1, thesis="Because.",
                                  evidence=[analyst.Evidence(url=url, claim="c")], risks=["r"],
                                  confidence="medium", invalidation="i")


class Env:
    def __init__(self, tmp_path):
        self.db_path = tmp_path / "desk.db"
        self.raw = tmp_path / "raw"
        self.lock = tmp_path / "nightly.lock"
        self.messages = []
        conn = db.connect(self.db_path)
        db.add_ticker(conn, "AAA", MIDNIGHT_WED)
        conn.close()

    def deps(self, analyze=good_analysis, prices=fake_prices):
        return nightly.Deps(
            fetch_prices=prices,
            gather=lambda t, day, fs, ns, closes: TickerData(data={"ticker": t}, urls={URL}, missing=[]),
            fetch_macro=lambda: ([{"series_id": "DGS10", "date": "2026-11-24", "value": 4.2}], []),
            analyze=analyze,
            digest=lambda summaries, macro: "Quiet night.",
            notify=self.messages.append,
        )

    def run(self, now, analyze=good_analysis, prices=fake_prices):
        return nightly.run(now=now, db_path=self.db_path, raw_dir=self.raw, lock_path=self.lock,
                           deps=self.deps(analyze, prices))

    def conn(self):
        return db.connect(self.db_path)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_first_run_creates_proposal(env):
    assert env.run(MIDNIGHT_WED) == "ok"
    c = env.conn()
    p = c.execute("SELECT * FROM proposals").fetchone()
    assert p["ticker"] == "AAA" and p["status"] == "pending" and p["late"] == 0
    assert p["as_of_date"] == "2026-11-24"
    assert c.execute("SELECT COUNT(*) FROM equity").fetchone()[0] == 1
    digest = db.latest_digest(c)
    assert digest is not None and digest["text"] == "Quiet night."
    assert db.latest_macro(c)["DGS10"]["value"] == 4.2
    assert (env.raw / "2026-11-24" / "ticker_AAA.json").exists()
    assert env.messages == ["1 proposal waiting for you."]
    assert not env.lock.exists()


def test_second_call_same_night_is_up_to_date(env):
    env.run(MIDNIGHT_WED)
    assert env.run(MIDNIGHT_WED) == "up-to-date"
    assert env.conn().execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_failed_ticker_is_retried_at_ten_and_marked_late(env):
    def limit(*a, **k):
        raise analyst.ClaudeError("Usage limit reached")

    assert env.run(MIDNIGHT_WED, analyze=limit) == "failed"
    c = env.conn()
    assert c.execute("SELECT error FROM run_tickers").fetchone()[0].startswith("ClaudeError")
    assert env.run(TEN_AM_WED) == "ok"
    runs = c.execute("SELECT kind, status FROM runs ORDER BY id").fetchall()
    assert [(r["kind"], r["status"]) for r in runs] == [("nightly", "failed"), ("retry", "ok")]
    assert c.execute("SELECT late FROM proposals").fetchone()[0] == 1


def test_unverified_source_blocks_proposal(env):
    def made_up(*a):
        return good_analysis(*a, url="https://made-up.example/x")

    assert env.run(MIDNIGHT_WED, analyze=made_up) == "ok"
    c = env.conn()
    assert c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0
    assert "Proposal rejected" in c.execute("SELECT error FROM run_tickers").fetchone()[0]
    assert c.execute("SELECT COUNT(*) FROM summaries").fetchone()[0] == 1


def test_hold_with_unverified_url_is_flagged(env):
    def hold_with_fake_url(*a):
        return analyst.TickerAnalysis(
            summary="Quiet.", action="hold", size_pct=0, thesis="No trade.",
            evidence=[analyst.Evidence(url="https://example.com", claim="made up")],
            risks=["r"], confidence="low", invalidation="If revenue falls 20%.")

    assert env.run(MIDNIGHT_WED, analyze=hold_with_fake_url) == "ok"
    c = env.conn()
    assert c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0
    assert "Analysis rejected" in c.execute("SELECT error FROM run_tickers").fetchone()[0]
    assert c.execute("SELECT COUNT(*) FROM summaries").fetchone()[0] == 1


def test_buy_with_ungrounded_number_is_rejected(env):
    def fabricated_number(ticker, data, port, past, missing):
        return analyst.TickerAnalysis(
            summary="Secret 94.6% growth.", action="buy", size_pct=0.1, thesis="Because.",
            evidence=[analyst.Evidence(url=URL, claim="up 94.6%")],
            risks=["r"], confidence="medium", invalidation="If it drops.")

    assert env.run(MIDNIGHT_WED, analyze=fabricated_number) == "ok"
    c = env.conn()
    assert c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0
    assert "number" in c.execute("SELECT error FROM run_tickers").fetchone()[0]


def test_portfolio_weights_shown_to_the_analyst_are_grounded(env):
    def cites_portfolio(ticker, data, port, past, missing):
        return analyst.TickerAnalysis(
            summary=f"The portfolio is {port['cash_pct']:.0%} cash.", action="buy", size_pct=0.1,
            thesis=f"Well under the {port['max_position_pct']:.0%} cap.",
            evidence=[analyst.Evidence(url=URL, claim="c")], risks=["r"], confidence="medium", invalidation="i")

    assert env.run(MIDNIGHT_WED, analyze=cites_portfolio) == "ok"
    c = env.conn()
    assert c.execute("SELECT error FROM run_tickers").fetchone()[0] is None
    assert c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 1


def test_lock_blocks_overlapping_run(env):
    from desk import lock
    lock.acquire(env.lock, MIDNIGHT_WED)
    assert env.run(MIDNIGHT_WED) == "locked"


def test_removed_ticker_with_open_proposal_is_still_priced(env):
    assert env.run(MIDNIGHT_WED) == "ok"
    c = env.conn()
    db.remove_ticker(c, "AAA")
    c.close()
    asked = []

    def recording_prices(tickers, start, end):
        asked.extend(tickers)
        return fake_prices(tickers, start, end)

    env.run(datetime(2026, 11, 28, 5, 0, tzinfo=UTC), prices=recording_prices)
    assert "AAA" in asked


def test_unexpected_crash_finishes_run_and_notifies(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(nightly.db, "summaries_for_day", boom)
    assert env.run(MIDNIGHT_WED) == "failed"
    row = env.conn().execute("SELECT status, finished_at, notes FROM runs").fetchone()
    assert row["status"] == "failed" and row["finished_at"] and "RuntimeError" in row["notes"]
    assert env.messages == ["Run failed: the nightly job crashed. Check data/logs/nightly.err.log."]
    assert not env.lock.exists()


def test_news_window_matches_filings_window(env):
    from datetime import date
    seen = []

    def gather(t, day, fs, ns, closes):
        seen.append((day, fs, ns))
        return TickerData(data={"ticker": t}, urls={URL}, missing=[])

    deps = env.deps()
    deps.gather = gather
    kw = dict(db_path=env.db_path, raw_dir=env.raw, lock_path=env.lock, deps=deps)
    assert nightly.run(now=MIDNIGHT_WED, **kw) == "ok"
    assert seen[-1] == (date(2026, 11, 24), date(2026, 11, 17), date(2026, 11, 17))
    # Friday Nov 27 session analyzed on Sat Nov 28; previous ok run was Nov 24.
    assert nightly.run(now=datetime(2026, 11, 28, 5, 0, tzinfo=UTC), **kw) == "ok"
    assert seen[-1] == (date(2026, 11, 27), date(2026, 11, 25), date(2026, 11, 25))


def test_news_window_reaches_back_to_before_a_tickers_own_failure(env):
    """A ticker that failed one night must still pick up that night's news/filings once it recovers,
    even if other tickers succeeded in the meantime (which advances the global last-ok date)."""
    from datetime import date

    c = env.conn()
    db.add_ticker(c, "BBB", MIDNIGHT_WED)
    c.close()
    windows = {}  # (ticker, day) -> news_since

    def gather(t, day, fs, ns, closes):
        windows[(t, day)] = ns
        return TickerData(data={"ticker": t}, urls={URL}, missing=[])

    def fail_bbb(t, data, port, past, missing):
        if t == "BBB":
            raise analyst.ClaudeError("Usage limit reached")
        return good_analysis(t, data, port, past, missing)

    def run_night(now, analyze):
        deps = env.deps(analyze=analyze)
        deps.gather = gather
        return nightly.run(now=now, db_path=env.db_path, raw_dir=env.raw, lock_path=env.lock, deps=deps)

    # Night 1: both ok on Tue Nov 24. BBB's last ok is now Nov 24.
    assert run_night(MIDNIGHT_WED, good_analysis) == "ok"
    # Night 2: Wed Nov 25 (analyzed Thu Nov 26 00:00 ET, a holiday). AAA ok, BBB fails -> partial run,
    # which advances the *global* last-ok date to Nov 25.
    assert run_night(datetime(2026, 11, 26, 5, 0, tzinfo=UTC), fail_bbb) == "partial"
    # Night 3: Fri Nov 27. BBB recovers; its window must start the day after its own last ok (Nov 24),
    # i.e. Nov 25 -- covering the night it failed -- not Nov 26 (the day after the global last ok).
    assert run_night(SAT_NOV_28, good_analysis) == "ok"
    assert windows[("BBB", date(2026, 11, 27))] == date(2026, 11, 25)


def test_news_window_never_reaches_back_more_than_30_days(env):
    from datetime import date, timedelta

    far_back = date(2026, 11, 24) - timedelta(days=50)
    c = env.conn()
    run_id = db.create_run(c, far_back, "nightly", MIDNIGHT_WED)
    db.finish_run(c, run_id, "ok", None, MIDNIGHT_WED)
    db.record_ticker(c, run_id, "AAA", "ok")
    c.close()
    windows = {}

    def gather(t, day, fs, ns, closes):
        windows[t] = ns
        return TickerData(data={"ticker": t}, urls={URL}, missing=[])

    deps = env.deps()
    deps.gather = gather
    assert nightly.run(now=MIDNIGHT_WED, db_path=env.db_path, raw_dir=env.raw, lock_path=env.lock, deps=deps) == "ok"
    assert windows["AAA"] == date(2026, 11, 24) - timedelta(days=30)


def test_partial_run_retries_only_failed_ticker(env):
    c = env.conn()
    db.add_ticker(c, "BBB", MIDNIGHT_WED)
    c.close()
    calls = []

    def flaky(t, *a):
        calls.append(("night", t))
        if t == "BBB":
            raise analyst.ClaudeError("Usage limit reached")
        return good_analysis(t, *a)

    assert env.run(MIDNIGHT_WED, analyze=flaky) == "partial"
    assert env.messages[-1] == "Partial run: 1 ticker failed. 1 proposal waiting for you."

    retried = []

    def ok_analyze(t, *a):
        retried.append(t)
        return good_analysis(t, *a)

    assert env.run(TEN_AM_WED, analyze=ok_analyze) == "ok"
    assert retried == ["BBB"]
    rows = env.conn().execute("SELECT ticker FROM proposals ORDER BY ticker").fetchall()
    assert [r["ticker"] for r in rows] == ["AAA", "BBB"]


SAT_NOV_28 = datetime(2026, 11, 28, 5, 0, tzinfo=UTC)  # analyzes Fri Nov 27


def _hold_aaa(env):
    """Give the paper portfolio an AAA position (synthetic fill)."""
    c = env.conn()
    pid = c.execute("SELECT id FROM proposals").fetchone()[0]
    c.execute("INSERT INTO fills (proposal_id, ticker, side, shares, price, filled_on) VALUES (?, 'AAA', 'buy', 10, 100, '2026-11-24')",
              (pid,))
    c.execute("UPDATE proposals SET status='filled' WHERE id=?", (pid,))
    c.commit()
    c.close()


def test_price_outage_skips_mark_to_market_and_flags_missing_prices(env):
    assert env.run(MIDNIGHT_WED) == "ok"
    _hold_aaa(env)
    seen = []

    def no_aaa_today(tickers, start, end):
        rows, _ = fake_prices(tickers, start, end)
        rows = [r for r in rows if not (r["ticker"] == "AAA" and r["date"] >= "2026-11-25")]
        return rows, (["AAA"] if "AAA" in tickers else [])

    def analyze(t, data, port, past, missing):
        seen.append(missing)
        return good_analysis(t, data, port, past, missing)

    assert env.run(SAT_NOV_28, analyze=analyze, prices=no_aaa_today) == "ok"
    c = env.conn()
    assert [r[0] for r in c.execute("SELECT date FROM equity ORDER BY date")] == ["2026-11-24"]
    notes = c.execute("SELECT notes FROM runs ORDER BY id DESC").fetchone()[0]
    assert "Mark-to-market skipped: no prices for AAA on 2026-11-27." in notes
    assert any("prices" in m for m in seen[-1])
    assert c.execute("SELECT incomplete_data FROM proposals WHERE as_of_date='2026-11-27'").fetchone()[0] == 1


def test_spy_outage_also_skips_mark_to_market(env):
    def no_spy(tickers, start, end):
        rows, _ = fake_prices(tickers, start, end)
        return [r for r in rows if r["ticker"] != "SPY"], ["SPY"]

    assert env.run(MIDNIGHT_WED, prices=no_spy) == "ok"
    c = env.conn()
    assert c.execute("SELECT COUNT(*) FROM equity").fetchone()[0] == 0
    assert "Mark-to-market skipped: no prices for SPY on 2026-11-24." in c.execute("SELECT notes FROM runs").fetchone()[0]


def test_backfill_overlaps_what_was_already_checked_for_splits(env):
    from datetime import date, timedelta

    from tests.helpers import seed_prices
    c = env.conn()
    last = date(2026, 11, 24) - timedelta(days=20)  # Nov 4
    seed_prices(c, "AAA", {last: (100.0, 101.0)})
    seed_prices(c, "SPY", {date(2026, 11, 20): (400.0, 401.0)})
    db.set_split_checked(c, "AAA", last)
    db.set_split_checked(c, "SPY", date(2026, 11, 20))
    c.commit()
    c.close()
    asked = []

    def recording(tickers, start, end):
        asked.append((tuple(tickers), start))
        return fake_prices(tickers, start, end)

    assert env.run(MIDNIGHT_WED, prices=recording) == "ok"
    starts = {t: s for ts, s in asked for t in ts}
    assert starts["AAA"] == last - timedelta(days=10)  # the gap is covered, plus the overlap
    assert starts["SPY"] == date(2026, 11, 10)


def test_ticker_never_checked_for_splits_is_fetched_from_its_first_stored_day(env):
    from datetime import date

    from tests.helpers import seed_prices
    c = env.conn()
    seed_prices(c, "AAA", {date(2026, 6, 1): (100.0, 101.0), date(2026, 11, 23): (100.0, 101.0)})
    c.close()
    asked = []

    def recording(tickers, start, end):
        asked.append((tuple(tickers), start))
        return fake_prices(tickers, start, end)

    assert env.run(MIDNIGHT_WED, prices=recording) == "ok"
    assert {t: s for ts, s in asked for t in ts}["AAA"] == date(2026, 6, 1)


def test_trade_without_evidence_is_dropped_not_failed(env):
    def no_evidence(t, data, port, past, missing):
        hold = analyst.TickerAnalysis(summary="Kept summary.", action="hold", size_pct=0, thesis="t", evidence=[],
                                      risks=[], confidence="low", invalidation="i")
        raise analyst.NoEvidenceError("no evidence", hold)

    assert env.run(MIDNIGHT_WED, analyze=no_evidence) == "ok"
    c = env.conn()
    assert c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0
    row = c.execute("SELECT status, error FROM run_tickers").fetchone()
    assert (row["status"], row["error"]) == ("ok", "Proposal dropped: no cited evidence.")
    assert "Kept summary." in c.execute("SELECT summary_json FROM summaries").fetchone()[0]


def test_analyze_is_told_how_many_citable_sources_exist(env):
    ports = []

    def spy_port(t, data, port, past, missing):
        ports.append(port)
        return good_analysis(t, data, port, past, missing)

    deps = env.deps(analyze=spy_port)
    deps.gather = lambda t, day, fs, ns, closes: TickerData(data={"ticker": t}, urls=set(), missing=[])
    nightly.run(now=MIDNIGHT_WED, db_path=env.db_path, raw_dir=env.raw, lock_path=env.lock, deps=deps)
    assert ports[-1]["citable_sources"] == 0


def test_late_flag_is_computed_per_ticker_at_proposal_time(env, monkeypatch):
    from datetime import timedelta
    c = env.conn()
    db.add_ticker(c, "BBB", MIDNIGHT_WED)
    c.close()
    offset = [timedelta(0)]
    real = nightly.clock.utcnow
    start = real()
    monkeypatch.setattr(nightly.clock, "utcnow", lambda: start + offset[0])

    def slow(t, *a):
        if t == "BBB":
            offset[0] = timedelta(hours=10)  # BBB's analysis finishes after the 9:30am open
        return good_analysis(t, *a)

    assert env.run(MIDNIGHT_WED, analyze=slow) == "ok"
    rows = env.conn().execute("SELECT ticker, late FROM proposals ORDER BY ticker").fetchall()
    assert [(r["ticker"], r["late"]) for r in rows] == [("AAA", 0), ("BBB", 1)]


def test_failed_notification_mentions_retry_only_for_nightly(env):
    def limit(*a, **k):
        raise analyst.ClaudeError("Usage limit reached")

    assert env.run(MIDNIGHT_WED, analyze=limit) == "failed"
    assert env.messages[-1] == "Run failed: no tickers were analyzed. A retry runs at 10am."
    assert env.run(TEN_AM_WED, analyze=limit) == "failed"
    assert env.messages[-1] == "Run failed: no tickers were analyzed. Check the Run log."
