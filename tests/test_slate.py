"""Daily 5-stock slate: cooldown, dual-class, sector cap, determinism, stale prices."""
from __future__ import annotations

from datetime import date, datetime, timezone

from desk import db, slate
from desk import market_calendar as mc
from tests.helpers import seed_prices

UTC = timezone.utc
SESSIONS = mc.sessions(date(2026, 1, 2), date(2026, 3, 31))  # ~60 NYSE sessions


def _company(
    ticker: str,
    *,
    issuer_id: str | None = None,
    sector: str = "Technology",
    market_cap: float = 1e9,
    price_as_of: date | None = None,
    has_catalyst: bool = False,
    has_screener: bool = False,
    catalyst_score: float = 0.0,
    screener_score: float = 0.0,
    name: str | None = None,
) -> slate.Company:
    return slate.Company(
        ticker=ticker,
        name=name or ticker,
        issuer_id=issuer_id or f"cik-{ticker}",
        sector=sector,
        market_cap=market_cap,
        price_as_of=price_as_of or SESSIONS[0],
        has_catalyst=has_catalyst,
        has_screener=has_screener,
        catalyst_score=catalyst_score,
        screener_score=screener_score,
    )


def _universe(n: int = 120, price_as_of: date | None = None) -> list[slate.Company]:
    """Large multi-sector universe so a 30-day replay can always find 5 names."""
    sectors = [
        "Technology", "Health Care", "Financials", "Energy", "Consumer Discretionary",
        "Industrials", "Utilities", "Materials", "Real Estate", "Communication Services",
        "Consumer Staples",
    ]
    out: list[slate.Company] = []
    for i in range(n):
        ticker = f"T{i:03d}"
        out.append(
            _company(
                ticker,
                sector=sectors[i % len(sectors)],
                market_cap=1e12 - i * 1e9,
                price_as_of=price_as_of or SESSIONS[0],
                has_catalyst=(i % 7 == 0),
                has_screener=(i % 5 == 0),
                catalyst_score=float(100 - i),
                screener_score=float(i % 97),
            )
        )
    # Dual share-class pairs that must never collide within cooldown.
    out.extend([
        _company("GOOG", issuer_id="1652044", sector="Communication Services",
                 market_cap=2e12, has_catalyst=True, catalyst_score=999, price_as_of=price_as_of or SESSIONS[0]),
        _company("GOOGL", issuer_id="1652044", sector="Communication Services",
                 market_cap=2e12 - 1, has_screener=True, screener_score=999,
                 price_as_of=price_as_of or SESSIONS[0]),
        _company("FOX", issuer_id="1754301", sector="Communication Services",
                 market_cap=2e10, has_catalyst=True, catalyst_score=998, price_as_of=price_as_of or SESSIONS[0]),
        _company("FOXA", issuer_id="1754301", sector="Communication Services",
                 market_cap=2e10 - 1, has_screener=True, screener_score=998,
                 price_as_of=price_as_of or SESSIONS[0]),
        _company("NWS", issuer_id="1564708", sector="Communication Services",
                 market_cap=1.5e10, has_catalyst=True, catalyst_score=997, price_as_of=price_as_of or SESSIONS[0]),
        _company("NWSA", issuer_id="1564708", sector="Communication Services",
                 market_cap=1.5e10 - 1, has_screener=True, screener_score=997,
                 price_as_of=price_as_of or SESSIONS[0]),
    ])
    return out


def test_selection_seed_is_date_derived_and_stable():
    assert slate.selection_seed(date(2026, 1, 5)) == slate.selection_seed(date(2026, 1, 5))
    assert slate.selection_seed(date(2026, 1, 5)) != slate.selection_seed(date(2026, 1, 6))


def test_deterministic_reproducibility_same_inputs_same_slate():
    session = SESSIONS[15]
    companies = _universe(price_as_of=session)
    a = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    b = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert a is not None and b is not None
    assert a.selection_seed == b.selection_seed == slate.selection_seed(session)
    assert [(c.ticker, c.selection_bucket, c.selection_reason) for c in a.cards] == [
        (c.ticker, c.selection_bucket, c.selection_reason) for c in b.cards
    ]


def test_exactly_five_or_refuse():
    session = SESSIONS[10]
    tiny = [_company(f"X{i}", sector="Technology", price_as_of=session) for i in range(4)]
    assert slate.select_slate(
        tiny, session_date=session, past_slates=[], last_completed_session=session,
    ) is None


def test_unknown_sector_excluded_cannot_bypass_diversity():
    session = SESSIONS[10]
    companies = [
        _company("A", sector="Technology", price_as_of=session),
        _company("B", sector="Technology", price_as_of=session),
        _company("C", sector="", price_as_of=session),
        _company("D", sector="   ", price_as_of=session),
        slate.Company("E", "E", "cik-E", sector="", market_cap=1e9, price_as_of=session),
        _company("F", sector="Health Care", price_as_of=session),
        _company("G", sector="Energy", price_as_of=session),
        _company("H", sector="Financials", price_as_of=session),
    ]
    # After dropping blank sectors, only 5 remain — must still succeed and never pick blanks.
    result = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    assert all(c.sector.strip() for c in result.cards)


def test_mixed_case_sector_labels_share_one_cap():
    """Technology / technology / TECHNOLOGY count as one sector — at most 2 on a slate."""
    session = SESSIONS[11]
    tech = [
        _company("TECH0", sector="Technology", has_catalyst=True, catalyst_score=300,
                 market_cap=9e12, price_as_of=session),
        _company("TECH1", sector="technology", has_catalyst=True, catalyst_score=290,
                 market_cap=8e12, price_as_of=session),
        _company("TECH2", sector="TECHNOLOGY", has_screener=True, screener_score=280,
                 market_cap=7e12, price_as_of=session),
        _company("TECH3", sector="TeChNoLoGy", has_screener=True, screener_score=270,
                 market_cap=6e12, price_as_of=session),
    ]
    fillers = [
        _company(f"F{i}", sector=s, market_cap=1e11 - i, price_as_of=session,
                 has_catalyst=(i < 2), catalyst_score=50 - i,
                 has_screener=(i >= 2), screener_score=40 - i)
        for i, s in enumerate(
            ["Health Care", "Financials", "Energy", "Utilities", "Materials", "Industrials"]
        )
    ]
    result = slate.select_slate(
        tech + fillers, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    tech_cards = [c for c in result.cards if c.sector.casefold() == "technology"]
    assert len(tech_cards) <= 2
    assert len(result.cards) == 5


def test_literal_unknown_sector_placeholders_excluded():
    """Unknown / unknown / UNKNOWN / N/A / None are missing sectors, not a bypass bucket."""
    session = SESSIONS[12]
    placeholders = [
        _company("U0", sector="Unknown", has_catalyst=True, catalyst_score=999,
                 market_cap=9e12, price_as_of=session),
        _company("U1", sector="unknown", has_catalyst=True, catalyst_score=998,
                 market_cap=8e12, price_as_of=session),
        _company("U2", sector="UNKNOWN", has_screener=True, screener_score=997,
                 market_cap=7e12, price_as_of=session),
        _company("U3", sector="N/A", has_screener=True, screener_score=996,
                 market_cap=6e12, price_as_of=session),
        _company("U4", sector="None", market_cap=5e12, price_as_of=session),
    ]
    real = [
        _company(f"R{i}", sector=s, market_cap=1e11 - i, price_as_of=session,
                 has_catalyst=True, catalyst_score=100 - i)
        for i, s in enumerate(
            ["Technology", "Health Care", "Financials", "Energy", "Utilities", "Materials"]
        )
    ]
    result = slate.select_slate(
        placeholders + real, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    tickers = {c.ticker for c in result.cards}
    assert tickers.isdisjoint({"U0", "U1", "U2", "U3", "U4"})
    assert all(c.sector.casefold() not in {"unknown", "n/a", "none"} for c in result.cards)


def test_stale_price_exclusion():
    session = SESSIONS[20]
    last_completed = mc.sessions(date(2026, 1, 2), session)[-2]  # prior session
    fresh = _company("FRESH", sector="Technology", price_as_of=last_completed, market_cap=9e12)
    stale = _company("STALE", sector="Technology", price_as_of=SESSIONS[0], market_cap=9e12)
    others = [
        _company(f"O{i}", sector=s, price_as_of=last_completed, market_cap=1e9 + i)
        for i, s in enumerate(
            ["Health Care", "Financials", "Energy", "Utilities", "Materials", "Industrials"]
        )
    ]
    result = slate.select_slate(
        [fresh, stale, *others], session_date=session, past_slates=[],
        last_completed_session=last_completed,
    )
    assert result is not None
    tickers = {c.ticker for c in result.cards}
    assert "STALE" not in tickers
    assert "FRESH" in tickers


def test_max_two_per_sector_on_a_slate():
    session = SESSIONS[12]
    # Force many Technology names with high scores.
    companies = [
        _company(f"TECH{i}", sector="Technology", has_catalyst=True, catalyst_score=1000 - i,
                 market_cap=1e12 - i, price_as_of=session)
        for i in range(10)
    ] + [
        _company(f"OTHER{i}", sector=s, has_screener=True, screener_score=100 - i,
                 market_cap=5e11 - i, price_as_of=session)
        for i, s in enumerate(["Health Care", "Financials", "Energy", "Utilities", "Materials"])
    ]
    result = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    from collections import Counter
    counts = Counter(c.sector for c in result.cards)
    assert all(n <= 2 for n in counts.values())
    assert len(result.cards) == 5


def test_dual_class_never_together_on_same_slate():
    session = SESSIONS[8]
    companies = _universe(price_as_of=session)
    result = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    tickers = {c.ticker for c in result.cards}
    issuers = [c.issuer_id for c in result.cards]
    assert len(issuers) == len(set(issuers))
    for a, b in (("GOOG", "GOOGL"), ("FOX", "FOXA"), ("NWS", "NWSA")):
        assert not ({a, b} <= tickers)


def test_multi_day_replay_cooldown_dual_class_and_sector(tmp_path=None):
    """Replay ~30 NYSE sessions: zero cooldown / dual-class / sector violations."""
    start_i = 12
    window = SESSIONS[start_i:start_i + 30]
    past: list[slate.PastSlate] = []
    published: list[slate.Slate] = []

    for session in window:
        companies = _universe(price_as_of=session)
        result = slate.select_slate(
            companies,
            session_date=session,
            past_slates=past,
            last_completed_session=session,
        )
        assert result is not None, f"refused slate on {session}"
        assert len(result.cards) == 5

        # Sector cap
        from collections import Counter
        counts = Counter(c.sector for c in result.cards)
        assert all(n <= 2 for n in counts.values()), (session, counts)

        # Dual-class on the day
        issuers = [c.issuer_id for c in result.cards]
        assert len(issuers) == len(set(issuers))
        tickers = {c.ticker for c in result.cards}
        for a, b in (("GOOG", "GOOGL"), ("FOX", "FOXA"), ("NWS", "NWSA")):
            assert not ({a, b} <= tickers)

        # Cooldown: no ticker or issuer from the prior 10 sessions
        cool = set(slate.cooldown_sessions(session))
        blocked_t, blocked_i = set(), set()
        for p in past:
            if p.session_date in cool:
                for card in p.cards:
                    blocked_t.add(card.ticker)
                    blocked_i.add(card.issuer_id)
        for card in result.cards:
            assert card.ticker not in blocked_t, (session, card.ticker)
            assert card.issuer_id not in blocked_i, (session, card.issuer_id)

        # Dual-class across cooldown: if GOOG appeared recently, GOOGL cannot appear now.
        for a, b in (("GOOG", "GOOGL"), ("FOX", "FOXA"), ("NWS", "NWSA")):
            if a in blocked_t or b in blocked_t:
                assert a not in tickers and b not in tickers

        published.append(result)
        past.append(slate.PastSlate(session_date=session, cards=list(result.cards)))

    assert len(published) == 30
    # Rotation actually moves: first and last slate differ.
    assert {c.ticker for c in published[0].cards} != {c.ticker for c in published[-1].cards}


def test_companies_from_db_uses_cached_profile_without_network():
    conn = db.connect(":memory:")
    now = datetime(2026, 1, 15, tzinfo=UTC)
    session = date(2026, 1, 14)
    db.upsert_universe_candidates(conn, [{"ticker": "AAA", "name": "Alpha"},
                                         {"ticker": "BBB", "name": "Beta"}], now)
    db.upsert_universe_company_profile(
        conn, "AAA", sector="Technology", issuer_id="111", market_cap=1e9, now=now,
    )
    db.upsert_universe_company_profile(
        conn, "BBB", sector="Health Care", issuer_id="222", market_cap=2e9, now=now,
    )
    seed_prices(conn, "AAA", {session: (10.0, 10.0)})
    seed_prices(conn, "BBB", {session: (20.0, 20.0)})
    companies = slate.companies_from_db(
        conn, catalyst_tickers={"AAA"}, screener_scores={"BBB": 80.0},
    )
    by_ticker = {c.ticker: c for c in companies}
    assert by_ticker["AAA"].has_catalyst and by_ticker["AAA"].issuer_id == "111"
    assert by_ticker["BBB"].has_screener and by_ticker["BBB"].sector == "Health Care"


def test_bucket_mix_prefers_catalyst_screener_anchor():
    session = SESSIONS[18]
    companies = []
    for i in range(5):
        companies.append(_company(
            f"CAT{i}", sector=["Technology", "Health Care", "Financials", "Energy", "Utilities"][i],
            has_catalyst=True, catalyst_score=100 - i, market_cap=1e9, price_as_of=session,
        ))
    for i in range(5):
        companies.append(_company(
            f"SCR{i}", sector=["Technology", "Health Care", "Financials", "Energy", "Utilities"][i],
            has_screener=True, screener_score=100 - i, market_cap=1e9, price_as_of=session,
        ))
    for i in range(5):
        companies.append(_company(
            f"BIG{i}", sector=["Materials", "Industrials", "Real Estate",
                               "Consumer Staples", "Communication Services"][i],
            market_cap=1e12 - i * 1e10, price_as_of=session,
        ))
    result = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    buckets = [c.selection_bucket for c in result.cards]
    assert buckets.count("catalyst") == 2
    assert buckets.count("screener") == 2
    assert buckets.count("anchor") == 1


def test_fallback_fills_only_after_every_target_bucket():
    """With no catalysts, the screener and anchor slots are still filled before any fallback."""
    session = SESSIONS[18]
    companies = [
        _company("SCR0", sector="Technology", has_screener=True, screener_score=90, price_as_of=session),
        _company("SCR1", sector="Energy", has_screener=True, screener_score=80, price_as_of=session),
        _company("BIG", sector="Technology", market_cap=1e12, price_as_of=session),
        _company("MID", sector="Utilities", market_cap=5e9, price_as_of=session),
        _company("SML", sector="Materials", market_cap=2e9, price_as_of=session),
    ]
    result = slate.select_slate(
        companies, session_date=session, past_slates=[], last_completed_session=session,
    )
    assert result is not None
    assert [(c.ticker, c.selection_bucket) for c in result.cards[:3]] == [
        ("SCR0", "screener"), ("SCR1", "screener"), ("BIG", "anchor"),
    ]
    assert {c.ticker for c in result.cards[3:]} == {"MID", "SML"}
    assert [c.selection_bucket for c in result.cards[3:]] == ["fallback", "fallback"]


def test_invalid_market_cap_is_excluded():
    session = SESSIONS[10]
    conn = db.connect(":memory:")
    now = datetime(2026, 1, 15, tzinfo=UTC)
    for ticker, cap in (("ZERO", 0.0), ("NEG", -1.0), ("INF", float("inf")), ("NAN", float("nan"))):
        db.upsert_universe_company_profile(conn, ticker, sector="Energy", issuer_id=ticker, market_cap=1e9,
                                           now=now, name=ticker)
        conn.execute("UPDATE universe_candidates SET market_cap=? WHERE ticker=?", (cap, ticker))
        seed_prices(conn, ticker, {session: (10.0, 10.0)})
        assert slate.eligible_companies(
            [_company(ticker, market_cap=cap, price_as_of=session)], session_date=session,
            past_slates=[], last_completed_session=session,
        ) == []
    assert slate.companies_from_db(conn) == []
