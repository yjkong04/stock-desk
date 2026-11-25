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
    assert db.latest_digest(c)["text"] == "Quiet night."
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
