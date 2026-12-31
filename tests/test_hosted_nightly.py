"""Offline tests for the hosted nightly job: timing, settlement, market refresh, refusal, dry run."""
from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta

import pytest

from desk import analyst, config, db, hosted_game, hosted_market, slate
from desk import market_calendar as mc
from desk.fetch import throttle
from desk.fetch.bundle import TickerData
from desk.hosted_analyst import Evidence, HostedCardAnalysis
from desk.hosted_game import Balances, Pick, StreakState
from desk.hosted_store import SCHEMA_PATH, AnalyzedCard, MemoryStore, PostgresStore, PublishedSlate, season_week
from desk.slate import Company
from scripts import hosted_nightly as hn
from tests.helpers import seed_prices

MON, TUE, WED, THU, FRI = (date(2025, 12, d) for d in (15, 16, 17, 18, 19))
SECTORS = ["Technology", "Healthcare", "Financial Services", "Energy", "Industrials", "Utilities"]


def evening(d: date) -> datetime:
    return mc.session_close(d) + timedelta(hours=2)


def universe(as_of: date, n: int = 40) -> list[Company]:
    return [Company(f"T{i:02d}", f"T{i:02d} Inc", f"CIK{i}", SECTORS[i % 6], 1e11 - i * 1e8, as_of)
            for i in range(n)]


def call(text="Orders improved.") -> HostedCardAnalysis:
    return HostedCardAnalysis(call="beat", confidence="medium", thesis=text,
                              evidence=[Evidence(url="https://news.example/1", claim=text)],
                              invalidation="Orders fall before the next open.", risks=["Demand slows."])


def deps(n: int = 40, analyze=lambda t: call(), **kw) -> hn.Deps:
    return hn.Deps(load_companies=lambda d: universe(d, n), analyze=analyze, **kw)


def prices(stock_step: float = 1.05, bench_step: float = 1.01):
    conn = db.connect(":memory:")
    days = mc.sessions(MON, FRI)
    seed_prices(conn, config.BENCHMARK, {d: (100 * bench_step ** i, 100.0) for i, d in enumerate(days)})
    for c in universe(MON):
        seed_prices(conn, c.ticker, {d: (100 * stock_step ** i, 100.0) for i, d in enumerate(days)})
    return conn


@pytest.fixture(params=["memory", "postgres"])
def world(request):
    """(store, add_picks, equity, streak). Postgres runs only with HOSTED_TEST_DATABASE_URL set."""
    if request.param == "memory":
        s = MemoryStore()

        def add(pid, sid, picks):
            s.picks[(pid, sid)] = picks

        def equity(pid):
            return [(d, r.balances.you, r.played) for (p, d), r in sorted(s.equity.items()) if p == pid]

        yield s, add, equity, lambda pid: s.streaks[pid].current
        return
    url = os.environ.get("HOSTED_TEST_DATABASE_URL")
    if not url:
        pytest.skip("HOSTED_TEST_DATABASE_URL not set")
    s = PostgresStore(url)
    s.apply_schema()
    s.apply_schema()
    s.conn.execute("TRUNCATE slates, players, universe_companies, events CASCADE")

    def add_pg(pid, sid, picks):
        s.conn.execute("INSERT INTO players (id) VALUES (%s) ON CONFLICT DO NOTHING", (pid,))
        for p in picks:
            s.conn.execute("INSERT INTO picks (player_id, slate_id, ticker, choice, allocation_pct, entry_amount) "
                           "VALUES (%s, %s, %s, %s, %s, 0)", (pid, sid, p.ticker, p.choice, p.allocation_pct))

    def equity_pg(pid):
        rows = s.conn.execute("SELECT session_date, you_value, played FROM equity_daily WHERE player_id=%s "
                              "ORDER BY session_date", (pid,)).fetchall()
        return [(r["session_date"], r["you_value"], r["played"]) for r in rows]

    yield s, add_pg, equity_pg, lambda pid: s.conn.execute(
        "SELECT current FROM streaks WHERE player_id=%s", (pid,)).fetchone()["current"]
    s.close()


P1, P2 = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))


def test_publishes_next_session_with_lock_in_future():
    store = MemoryStore()
    r = hn.run(now=evening(MON), store=store, price_conn=prices(), deps=deps())
    assert r.published and r.session_date == TUE.isoformat() and r.slate_id is not None
    assert store.slates[r.slate_id].locks_at == mc.session_open(TUE) > evening(MON)


def test_friday_and_pre_open_runs_target_same_session():
    monday = date(2025, 12, 22)
    assert hn.resolve_session(evening(FRI)) == monday
    assert hn.resolve_session(mc.session_open(monday) - timedelta(hours=2)) == monday


def test_no_publish_once_session_has_opened():
    store = MemoryStore()
    midday = mc.session_open(TUE) + timedelta(hours=1)
    r = hn.run(now=midday, store=store, price_conn=prices(), deps=deps())
    assert not r.published and "already opened" in r.reason
    r = hn.run(now=evening(MON), store=store, price_conn=prices(), deps=deps(now=lambda: midday))
    assert not r.published and not store.slates


def test_fewer_than_five_refuses_cleanly():
    store = MemoryStore()
    r = hn.run(now=evening(MON), store=store, price_conn=prices(), deps=deps(n=4))
    assert not r.published and r.slate_id is None and "fewer than 5" in r.reason and not store.slates


def test_rerun_does_not_duplicate_or_reanalyze():
    store, conn = MemoryStore(), prices()
    a = hn.run(now=evening(MON), store=store, price_conn=conn, deps=deps())
    b = hn.run(now=evening(MON), store=store, price_conn=conn, deps=deps(analyze=lambda t: 1 / 0))
    assert not b.published and b.slate_id == a.slate_id and len(store.slates) == 1


def test_settlement_is_idempotent_and_missed_days_apply(world):
    store, add, equity, streak = world
    conn = prices()
    tue = hn.run(now=evening(MON), store=store, price_conn=conn, deps=deps())
    add(P1, tue.slate_id, [Pick(t, "beat") for t in tue.tickers])

    wed = hn.run(now=evening(TUE), store=store, price_conn=conn, deps=deps())
    assert wed.settled == [] and not set(wed.tickers) & set(tue.tickers)  # cooldown respected
    add(P2, wed.slate_id, [Pick(wed.tickers[0], "beat")])

    stored = store.unsettled_slates()[0]
    thu = hn.run(now=evening(WED), store=store, price_conn=conn, deps=deps())
    assert thu.settled == [TUE.isoformat()]
    assert equity(P1) == [(TUE, pytest.approx(10_500), True)] and streak(P1) == 1
    assert equity(P2) == []  # not in the game before their first picks

    # A retry, even one holding the stale slate, changes nothing.
    assert not hn.settle_slate(store, conn, stored)
    assert hn.run(now=evening(WED), store=store, price_conn=conn, deps=deps()).settled == []
    assert streak(P1) == 1

    hn.run(now=evening(THU), store=store, price_conn=conn, deps=deps())
    assert equity(P1)[-1] == (WED, pytest.approx(10_605), False) and streak(P1) == 0
    assert equity(P2) == [(WED, pytest.approx(10_180), True)]


def test_missing_open_defers_settlement_but_still_publishes(world):
    store, add, equity, _ = world
    conn = prices()
    tue = hn.run(now=evening(MON), store=store, price_conn=conn, deps=deps())
    add(P1, tue.slate_id, [Pick(tue.tickers[0], "beat")])
    hn.run(now=evening(TUE), store=store, price_conn=conn, deps=deps())
    gone = tue.tickers[1]
    conn.execute("DELETE FROM prices WHERE ticker=? AND date=?", (gone, WED.isoformat()))

    r = hn.run(now=evening(THU), store=store, price_conn=conn, deps=deps())
    assert r.published and r.settled == [] and r.deferred is not None and r.deferred.startswith(TUE.isoformat())
    assert equity(P1) == [] and len(store.unsettled_slates()) == 3

    seed_prices(conn, gone, {WED: (110.25, 110.25)})
    r = hn.run(now=evening(THU), store=store, price_conn=conn, deps=deps())
    assert r.settled == [TUE.isoformat(), WED.isoformat()] and r.deferred is None
    assert [e[2] for e in equity(P1)] == [True, False]


def test_unsigned_seed_round_trips(world):
    store = world[0]
    day = next(d for d in mc.sessions(MON, date(2026, 3, 1)) if slate.selection_seed(d) > 2**63 - 1)
    selected = slate.select_slate(universe(day), session_date=day, past_slates=[], last_completed_session=day)
    assert selected is not None
    pub = PublishedSlate(day, selected.selection_seed, mc.session_open(day), evening(MON),
                         [AnalyzedCard(c, call()) for c in selected.cards])
    sid = store.publish_slate(pub)
    assert sid is not None and store.publish_slate(pub) is None
    if isinstance(store, PostgresStore):
        assert store.conn.execute("SELECT selection_seed FROM slates").fetchone()["selection_seed"] == \
            selected.selection_seed
        assert store.conn.execute("SELECT risks_json FROM slate_cards").fetchone()["risks_json"] == ["Demand slows."]
    assert "selection_seed  NUMERIC(20, 0)" in SCHEMA_PATH.read_text()


def test_analysis_cleanup_and_failures():
    selected = slate.select_slate(universe(MON), session_date=TUE, past_slates=[], last_completed_session=MON)
    assert selected is not None
    cards = hn.analyze_cards(selected, lambda t: call(text="Beats $SPY and SPY."))
    assert cards[0].analysis.thesis == "Beats S&P 500 and S&P 500."
    assert cards[0].analysis.evidence[0].claim == "Beats S&P 500 and S&P 500."

    def bad(t):
        raise analyst.AnalysisError("ungrounded")

    def down(t):
        raise analyst.ClaudeError("401")

    fallen = hn.analyze_cards(selected, bad)
    assert {c.analysis.call for c in fallen} == {"hold"}
    assert all("Grok did not return an answer" in c.analysis.thesis for c in fallen)
    assert all("Claude" not in c.analysis.thesis for c in fallen)
    with pytest.raises(analyst.ClaudeError):
        hn.analyze_cards(selected, down)


def fake_fetch(tickers, start, end):
    rows = [{"ticker": t, "date": d.isoformat(), "open": 100 + i, "close": 100 + i, "split_ratio": None,
             "source": "test"} for t in tickers for i, d in enumerate(mc.sessions(start, end))]
    return rows, []


def sources(lookups):
    def overview(t):
        lookups.append(t)
        return {"name": t, "sector": SECTORS[int(t[1:]) % 6], "market_cap": 1e10}
    return hosted_market.Sources(
        candidates=[{"ticker": f"T{i:02d}", "name": f"T{i}"} for i in range(12)], fetch_prices=fake_fetch,
        overview=overview, cik=lambda t: int(t[1:]) + 1, limiter=throttle.RateLimiter(1e9))


def test_live_wiring_works_from_empty_database(world):
    store, add, equity, _ = world
    lookups: list[str] = []
    src = sources(lookups)
    for d in (MON, TUE, WED):
        conn = db.connect(":memory:")
        now = evening(d)
        r = hn.run(now=now, store=store, price_conn=conn, deps=hn.Deps(
            load_companies=lambda day: hosted_market.refresh_universe(conn, store, src, day, now),
            analyze=lambda t: call(),
            load_settlement_prices=lambda ts, first, day: hosted_market.load_settlement_prices(
                conn, fake_fetch, ts, first, day, now)))
        if d == MON:
            add(P1, r.slate_id, [Pick(r.tickers[0], "beat")])
    assert len(lookups) == 12  # later nights reuse cached profiles
    assert r.settled == [TUE.isoformat()] and len(equity(P1)) == 1
    assert not r.published  # 12 names, 10 on cooldown


def test_profile_budget_and_failures_keep_cache():
    store, lookups = MemoryStore(), []
    src = sources(lookups)
    assert len(hosted_market.refresh_profiles(store, src, evening(MON), 1, budget=5)) == 5
    assert len(hosted_market.refresh_profiles(store, src, evening(MON), 1)) == 12
    src.overview = lambda t: {"sector": None, "market_cap": None}
    later = evening(MON) + timedelta(days=8)
    kept = hosted_market.refresh_profiles(store, src, later, 1)
    assert len(kept) == 12 and all(p.updated_at == evening(MON) for p in kept.values())


def test_provider_outage_is_an_error():
    conn = db.connect(":memory:")
    with pytest.raises(hosted_market.MarketDataError):
        hosted_market.load_prices(conn, lambda ts, s, e: ([], list(ts)), [f"X{i}" for i in range(60)],
                                  MON, TUE, evening(TUE))


def test_analyzer_gets_prices_and_grounded_urls():
    conn, seen = db.connect(":memory:"), {}
    hosted_market.load_prices(conn, fake_fetch, ["T01", config.BENCHMARK], MON - timedelta(days=60), MON,
                              evening(MON))

    def gather(t, **kw):
        seen.update(kw)
        return TickerData({"recent_closes": kw["recent_closes"]}, {"https://news.example/1"}, [])

    def runner(prompt, schema):
        seen["prompt"] = prompt
        return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "",
                           "structured_output": call().model_dump()})

    assert hosted_market.make_analyzer(conn, MON, None, runner, gather)("T01").call == "beat"
    assert len(seen["recent_closes"]) == 30 and "quant_signals" in seen["prompt"]


def test_cli_dry_run_settles_and_publishes(capsys, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://must-not-be-used")
    assert hn.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    body = json.loads(out)
    assert body["dry_run"] and body["published"] and len(body["tickers"]) == 5 and len(body["settled"]) == 1
    assert body["benchmark"] == "S&P 500" and "SPY" not in out
    assert datetime.fromisoformat(body["locks_at"]) > datetime.fromisoformat(hn.DRY_RUN_NOW)


def test_cli_live_requires_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert hn.main([]) == 2


def test_season_week():
    assert season_week(date(2025, 12, 23)) == "2025-W52"
    assert season_week(date(2027, 1, 1)) == "2026-W53"


def test_web_parity_fixture_matches_python():
    """web/tests/game.test.ts checks the same fixture, so a change here can't drift from the web math."""
    fixture = json.loads((config.ROOT / "web" / "tests" / "fixtures" / "parity.json").read_text())
    for day, week in fixture["weeks"].items():
        assert season_week(date.fromisoformat(day)) == week
    for c in fixture["cases"]:
        day = date.fromisoformat(c["session_date"])
        conn = db.connect(":memory:")
        for t, r in {**c["returns"], config.BENCHMARK: c["sp500_return"]}.items():
            seed_prices(conn, t, {day: (100.0, 100.0), mc.next_trading_day(day): (100.0 * (1 + r), 100.0)})
        tickers = sorted(c["calls"])
        last = c["streak"]["last_played_session"]
        got = hosted_game.settle_day(
            conn, session_date=day, balances=Balances(**c["balances"]), you_picks=[Pick(**p) for p in c["picks"]],
            claude_picks=hosted_game.default_claude_picks(tickers, c["calls"]), slate_tickers=tickers,
            streak=StreakState(c["streak"]["current"], c["streak"]["best"], date.fromisoformat(last) if last else None))
        want = c["expected"]
        for k, v in want["balances"].items():
            assert getattr(got.balances, k) == pytest.approx(v)
        assert got.remainder_pct == want["remainder_pct"]
        assert (got.streak.current, got.streak.best) == (want["streak"]["current"], want["streak"]["best"])
        assert [a.dollar_vs_sp500 for a in got.you_attributions] == pytest.approx(want["dollars"])
        assert season_week(day) == c["season_week"]
