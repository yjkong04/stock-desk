"""Offline unit tests for scripts/hosted_nightly.py: dry-run, idempotent settle, <5 refusal."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from desk import db, hosted_game, slate
from desk import market_calendar as mc
from desk.hosted_analyst import HostedCardAnalysis
from desk.slate import Company, SlateCard
from scripts import hosted_nightly as hn
from tests.helpers import seed_prices

# After the Tuesday 2025-12-23 close → last completed session is that Tuesday.
AFTER_CLOSE_TUE = datetime(2025, 12, 24, 1, 0, tzinfo=timezone.utc)  # Wed 8pm ET? Use noon UTC Wed
# 2025-12-23 is a Tuesday NYSE session. Wednesday 2025-12-24 05:00 UTC ≈ midnight ET.
MIDNIGHT_WED = datetime(2025, 12, 24, 5, 0, tzinfo=timezone.utc)
SESSION = date(2025, 12, 23)
NEXT = mc.next_trading_day(SESSION)


def _company(ticker: str, sector: str = "Technology", cap: float = 1e11) -> Company:
    return Company(
        ticker=ticker,
        name=f"{ticker} Inc",
        issuer_id=f"CIK-{ticker}",
        sector=sector,
        market_cap=cap,
        price_as_of=SESSION,
        has_catalyst=True,
        has_screener=True,
        catalyst_score=1.0,
        screener_score=1.0,
    )


def _universe(n: int = 30) -> list[Company]:
    sectors = ["Technology", "Health Care", "Financials", "Energy", "Consumer Discretionary",
               "Industrials", "Utilities", "Materials"]
    return [
        _company(f"T{i:02d}", sector=sectors[i % len(sectors)], cap=1e11 - i * 1e8)
        for i in range(n)
    ]


def _seed_price_conn(tickers: list[str]) -> object:
    conn = db.connect(":memory:")
    for t in tickers + ["SPY"]:
        base = 400.0 if t == "SPY" else 100.0
        seed_prices(conn, t, {SESSION: (base, base), NEXT: (base * 1.01, base * 1.01)})
    return conn


def _hold(ticker: str) -> HostedCardAnalysis:
    return hn.hold_analysis(ticker)


def test_dry_run_publishes_five_without_postgres_or_anthropic():
    store = hn.MemoryStore()
    companies = _universe(40)
    tickers = [c.ticker for c in companies]
    conn = _seed_price_conn(tickers)
    deps = hn.Deps(load_companies=lambda: companies, analyze=_hold)
    result = hn.run(
        now=MIDNIGHT_WED, store=store, price_conn=conn, deps=deps, dry_run=True
    )
    assert result.dry_run is True
    assert result.published is True
    assert result.slate_id is not None
    assert len(result.tickers) == 5
    assert "SPY" not in result.tickers
    assert result.reason == "published"
    # Cards use hold + S&P 500 wording
    cards = store.cards[result.slate_id]
    assert len(cards) == 5
    for c in cards:
        assert c["claude_call"] == "hold"
        assert "SPY" not in c["thesis"]
        assert "S&P 500" in c["thesis"]


def test_fewer_than_five_refuses_cleanly():
    store = hn.MemoryStore()
    companies = _universe(3)  # too few after filters still < 5
    conn = _seed_price_conn([c.ticker for c in companies])
    deps = hn.Deps(load_companies=lambda: companies, analyze=_hold)
    result = hn.run(
        now=MIDNIGHT_WED, store=store, price_conn=conn, deps=deps, dry_run=True
    )
    assert result.published is False
    assert result.slate_id is None
    assert "fewer than 5" in result.reason
    assert store.slates == {}


def test_settlement_is_idempotent():
    store = hn.MemoryStore()
    companies = _universe(40)
    tickers = [c.ticker for c in companies]
    conn = _seed_price_conn(tickers)
    deps = hn.Deps(load_companies=lambda: companies, analyze=_hold)

    first = hn.run(now=MIDNIGHT_WED, store=store, price_conn=conn, deps=deps, dry_run=True)
    assert first.published is True
    sid = first.slate_id
    assert sid is not None

    # Pretend this slate is "yesterday": move clocks by publishing earlier session and
    # settling with prices already present.
    settled_once = hn.settle_prior_slate(store, price_conn=conn, now=MIDNIGHT_WED)
    assert settled_once is True
    rows_after_first = dict(store.settlements)

    settled_twice = hn.settle_prior_slate(store, price_conn=conn, now=MIDNIGHT_WED)
    assert settled_twice is True
    assert store.settlements == rows_after_first
    # upsert returns False on the second pass for every ticker
    for ticker in first.tickers:
        assert store.upsert_settlement(sid, ticker, 0.0, 0.0) is False


def test_re_run_same_session_does_not_duplicate_slate():
    store = hn.MemoryStore()
    companies = _universe(40)
    conn = _seed_price_conn([c.ticker for c in companies])
    deps = hn.Deps(load_companies=lambda: companies, analyze=_hold)
    a = hn.run(now=MIDNIGHT_WED, store=store, price_conn=conn, deps=deps, dry_run=True)
    b = hn.run(now=MIDNIGHT_WED, store=store, price_conn=conn, deps=deps, dry_run=True)
    assert a.published is True
    assert b.published is False
    assert b.reason == "slate already published for session_date"
    assert b.slate_id == a.slate_id
    assert len(store.slates) == 1


def test_cli_dry_run_exits_zero(tmp_path: Path, capsys):
    # Empty companies → clean refusal, still exit 0.
    db_path = tmp_path / "empty.db"
    db.connect(db_path).close()
    code = hn.main(["--dry-run", "--db", str(db_path), "--now", MIDNIGHT_WED.isoformat()])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["published"] is False
    assert out["benchmark"] == "S&P 500"
    assert "SPY" not in json.dumps(out)
    assert "Not investment advice" in out["disclaimer"]


def test_season_week_iso_monday_based():
    # 2025-12-23 is a Tuesday in ISO week 52 of 2025.
    assert hn.season_week(date(2025, 12, 23)) == "2025-W52"
    assert hn.season_week(date(2026, 1, 5)) == "2026-W02"


def test_hold_analysis_never_mentions_spy():
    a = hn.hold_analysis("AAPL")
    blob = a.model_dump_json()
    assert "SPY" not in blob
    assert "S&P 500" in a.thesis


def test_publish_refuses_short_analyzed_list():
    store = hn.MemoryStore()
    selected = slate.Slate(
        session_date=SESSION,
        selection_seed=1,
        cards=tuple(
            SlateCard(
                ticker=f"T{i}",
                name=f"T{i}",
                issuer_id=f"C{i}",
                sector="Technology",
                selection_bucket="fallback",
                selection_reason="x",
            )
            for i in range(5)
        ),
    )
    # Only 2 analyzed → refuse
    analyzed = [
        hn.AnalyzedCard(card=selected.cards[0], analysis=_hold("T0")),
        hn.AnalyzedCard(card=selected.cards[1], analysis=_hold("T1")),
    ]
    assert hn.publish(store, selected=selected, analyzed=analyzed, now=MIDNIGHT_WED) is None
    assert store.slates == {}
