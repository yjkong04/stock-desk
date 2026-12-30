#!/usr/bin/env python3
"""Hosted-game nightly publisher: settle → refresh → select 5 → analyze → publish.

Reuses desk/hosted_game, desk/slate, desk/hosted_analyst, desk/market_calendar rather than
duplicating settlement or slate math. Supports --dry-run for offline testing without live
Postgres or Anthropic credentials.

When fewer than 5 valid companies remain, publishes no slate and exits cleanly.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desk import config, db, hosted_analyst, hosted_game, slate  # noqa: E402
from desk import market_calendar as mc  # noqa: E402
from desk.hosted_analyst import HostedCardAnalysis  # noqa: E402
from desk.hosted_game import Choice, Pick  # noqa: E402
from desk.slate import Company, PastSlate, Slate, SlateCard  # noqa: E402

log = logging.getLogger("hosted_nightly")

MARKET_TZ = ZoneInfo(config.MARKET_TZ)
DISCLAIMER = "Paper-trading experiment with simulated money. Not investment advice."
BENCHMARK_LABEL = hosted_game.BENCHMARK_LABEL  # "S&P 500"


class HostedStore(Protocol):
    """Persistence for the hosted game. MemoryStore for dry-run; Postgres when DATABASE_URL is set."""

    def latest_slate(self) -> dict[str, Any] | None: ...
    def slate_by_session(self, session_date: date) -> dict[str, Any] | None: ...
    def past_slates(self, limit: int = 20) -> list[PastSlate]: ...
    def settlements_for(self, slate_id: int) -> dict[str, dict[str, float]]: ...
    def upsert_settlement(
        self, slate_id: int, ticker: str, stock_return: float, sp500_return: float
    ) -> bool: ...
    def list_players_with_picks(self, slate_id: int) -> list[dict[str, Any]]: ...
    def player_equity_before(self, player_id: str, session_date: date) -> dict[str, float]: ...
    def player_streak(self, player_id: str) -> hosted_game.StreakState: ...
    def save_equity_and_streak(
        self,
        player_id: str,
        session_date: date,
        settlement: hosted_game.DaySettlement,
    ) -> None: ...
    def publish_slate(
        self,
        published: "PublishedSlate",
    ) -> int | None: ...
    def upsert_universe(self, companies: list[Company], now: datetime) -> None: ...


@dataclass
class AnalyzedCard:
    card: SlateCard
    analysis: HostedCardAnalysis


@dataclass
class PublishedSlate:
    session_date: date
    selection_seed: int
    locks_at: datetime
    published_at: datetime
    cards: list[AnalyzedCard]


@dataclass
class NightlyResult:
    session_date: date | None
    settled_prior: bool
    published: bool
    slate_id: int | None
    reason: str
    dry_run: bool
    tickers: list[str] = field(default_factory=list)


@dataclass
class MemoryStore:
    """In-memory store used by --dry-run and unit tests. Never talks to the network."""

    slates: dict[int, dict[str, Any]] = field(default_factory=dict)
    cards: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    settlements: dict[tuple[int, str], dict[str, float]] = field(default_factory=dict)
    picks: dict[tuple[str, int], list[Pick]] = field(default_factory=dict)
    equity: dict[tuple[str, date], dict[str, Any]] = field(default_factory=dict)
    streaks: dict[str, hosted_game.StreakState] = field(default_factory=dict)
    universe: dict[str, Company] = field(default_factory=dict)
    _next_id: int = 1

    def latest_slate(self) -> dict[str, Any] | None:
        if not self.slates:
            return None
        sid = max(self.slates)
        row = dict(self.slates[sid])
        row["id"] = sid
        return row

    def slate_by_session(self, session_date: date) -> dict[str, Any] | None:
        for sid, row in self.slates.items():
            if row["session_date"] == session_date:
                out = dict(row)
                out["id"] = sid
                return out
        return None

    def past_slates(self, limit: int = 20) -> list[PastSlate]:
        rows = sorted(self.slates.items(), key=lambda kv: kv[1]["session_date"], reverse=True)
        out: list[PastSlate] = []
        for sid, row in rows[:limit]:
            cards = [
                SlateCard(
                    ticker=c["ticker"],
                    name=c.get("name", c["ticker"]),
                    issuer_id=c["issuer_id"],
                    sector=c["sector"],
                    selection_bucket=c["selection_bucket"],
                    selection_reason=c["selection_reason"],
                )
                for c in self.cards.get(sid, [])
            ]
            out.append(PastSlate(session_date=row["session_date"], cards=cards))
        return out

    def settlements_for(self, slate_id: int) -> dict[str, dict[str, float]]:
        return {
            ticker: vals
            for (sid, ticker), vals in self.settlements.items()
            if sid == slate_id
        }

    def upsert_settlement(
        self, slate_id: int, ticker: str, stock_return: float, sp500_return: float
    ) -> bool:
        key = (slate_id, ticker.upper())
        if key in self.settlements:
            return False  # already settled — idempotent no-op
        self.settlements[key] = {
            "stock_return": stock_return,
            "sp500_return": sp500_return,
        }
        return True

    def list_players_with_picks(self, slate_id: int) -> list[dict[str, Any]]:
        out = []
        for (player_id, sid), picks in self.picks.items():
            if sid == slate_id:
                out.append({"player_id": player_id, "picks": picks})
        return out

    def player_equity_before(self, player_id: str, session_date: date) -> dict[str, float]:
        prior = [
            (d, row)
            for (pid, d), row in self.equity.items()
            if pid == player_id and d < session_date
        ]
        if not prior:
            bal = hosted_game.starting_balances()
            return {"you": bal.you, "claude": bal.claude, "sp500": bal.sp500}
        _, row = max(prior, key=lambda x: x[0])
        return {
            "you": float(row["you_value"]),
            "claude": float(row["claude_value"]),
            "sp500": float(row["sp500_value"]),
        }

    def player_streak(self, player_id: str) -> hosted_game.StreakState:
        return self.streaks.get(player_id, hosted_game.StreakState())

    def save_equity_and_streak(
        self,
        player_id: str,
        session_date: date,
        settlement: hosted_game.DaySettlement,
    ) -> None:
        week = season_week(session_date)
        self.equity[(player_id, session_date)] = {
            "season_week": week,
            "you_value": settlement.balances.you,
            "claude_value": settlement.balances.claude,
            "sp500_value": settlement.balances.sp500,
            "benchmark_remainder_pct": settlement.remainder_pct,
            "played": settlement.played,
        }
        self.streaks[player_id] = settlement.streak

    def publish_slate(self, published: PublishedSlate) -> int | None:
        if self.slate_by_session(published.session_date) is not None:
            existing = self.slate_by_session(published.session_date)
            assert existing is not None
            return int(existing["id"])  # idempotent re-publish returns existing id
        if len(published.cards) < slate.SLATE_SIZE:
            return None
        sid = self._next_id
        self._next_id += 1
        self.slates[sid] = {
            "session_date": published.session_date,
            "published_at": published.published_at,
            "locks_at": published.locks_at,
            "selection_seed": published.selection_seed,
        }
        self.cards[sid] = [
            {
                "ticker": a.card.ticker,
                "name": a.card.name,
                "issuer_id": a.card.issuer_id,
                "sector": a.card.sector,
                "selection_bucket": a.card.selection_bucket,
                "selection_reason": a.card.selection_reason,
                "claude_call": a.analysis.call,
                "thesis": a.analysis.thesis,
                "evidence_json": [e.model_dump() for e in a.analysis.evidence],
                "invalidation": a.analysis.invalidation,
                "confidence": a.analysis.confidence,
            }
            for a in published.cards
        ]
        return sid

    def upsert_universe(self, companies: list[Company], now: datetime) -> None:
        for c in companies:
            self.universe[c.ticker.upper()] = c


def season_week(session_date: date) -> str:
    """ISO week label (Monday-based), e.g. 2026-W01."""
    iso = session_date.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def resolve_session(now: datetime) -> date:
    """NYSE session the nightly job publishes for (last completed session after close)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return mc.last_completed_session(now)


def locks_at_for(session_date: date) -> datetime:
    """Picks lock at the session open (open → next-open settlement)."""
    return mc.session_open(session_date)


def hold_analysis(ticker: str) -> HostedCardAnalysis:
    """Offline / dry-run analyzer: hold with empty evidence (tracks the S&P 500)."""
    return HostedCardAnalysis(
        call="hold",
        confidence="low",
        thesis=f"Insufficient offline evidence for {ticker}; tracking the {BENCHMARK_LABEL}.",
        evidence=[],
        invalidation=f"A clear catalyst before the next open would reopen the {ticker} call.",
        risks=["Offline dry-run path does not call Anthropic."],
    )


def settle_prior_slate(
    store: HostedStore,
    *,
    price_conn,
    now: datetime,
) -> bool:
    """Settle the latest published slate once prices for the next open exist.

    Idempotent: existing settlement rows are left untouched. Returns True when a settle
    pass ran (including a no-op because everything was already settled).
    """
    latest = store.latest_slate()
    if latest is None:
        return False
    session_date: date = latest["session_date"]
    if isinstance(session_date, str):
        session_date = date.fromisoformat(session_date)
    next_session = mc.next_trading_day(session_date)
    # Need the next open to exist before settling.
    try:
        hosted_game.sp500_return(price_conn, session_date, next_session)
    except ValueError:
        log.info(
            "Prior slate %s not yet settleable (missing open on %s).",
            session_date.isoformat(),
            next_session.isoformat(),
        )
        return False

    slate_id = int(latest["id"])
    card_rows = []
    if isinstance(store, MemoryStore):
        card_rows = store.cards.get(slate_id, [])
    else:
        card_rows = latest.get("cards") or []

    tickers = [str(c["ticker"]).upper() for c in card_rows]
    if not tickers and isinstance(store, MemoryStore):
        tickers = [c["ticker"] for c in store.cards.get(slate_id, [])]

    existing = store.settlements_for(slate_id)
    bench_r = hosted_game.sp500_return(price_conn, session_date, next_session)
    wrote = 0
    stock_returns: dict[str, float] = {}
    for ticker in tickers:
        if ticker in existing:
            stock_returns[ticker] = float(existing[ticker]["stock_return"])
            continue
        stock_r = hosted_game.open_to_open_return(price_conn, ticker, session_date, next_session)
        stock_returns[ticker] = stock_r
        if store.upsert_settlement(slate_id, ticker, stock_r, bench_r):
            wrote += 1

    # Update player equity for anyone who locked picks (missed players track 100% S&P 500).
    players = store.list_players_with_picks(slate_id)
    played_ids = {p["player_id"] for p in players}
    for row in players:
        player_id = row["player_id"]
        picks: list[Pick] = row["picks"]
        before = store.player_equity_before(player_id, session_date)
        balances = hosted_game.Balances(
            you=before["you"], claude=before["claude"], sp500=before["sp500"]
        )
        # Claude picks from published calls when available.
        claude_calls: dict[str, Choice] = {}
        for c in card_rows:
            call = str(c.get("claude_call", "hold")).lower()
            if call in ("beat", "trail", "hold"):
                claude_calls[str(c["ticker"]).upper()] = call  # type: ignore[assignment]
        claude_picks = hosted_game.default_claude_picks(tickers, claude_calls)
        result = hosted_game.settle_day(
            price_conn,
            session_date=session_date,
            balances=balances,
            you_picks=picks,
            claude_picks=claude_picks,
            slate_tickers=tickers,
            streak=store.player_streak(player_id),
        )
        store.save_equity_and_streak(player_id, session_date, result)

    log.info(
        "Settled slate %s (%s): %d new settlement row(s), %d player(s).",
        slate_id,
        session_date.isoformat(),
        wrote,
        len(played_ids),
    )
    return True


def select_or_refuse(
    companies: list[Company],
    *,
    session_date: date,
    past: list[PastSlate],
    last_completed: date,
) -> Slate | None:
    return slate.select_slate(
        companies,
        session_date=session_date,
        past_slates=past,
        last_completed_session=last_completed,
    )


def analyze_cards(
    selected: Slate,
    *,
    analyze: Callable[[str], HostedCardAnalysis],
) -> list[AnalyzedCard]:
    out: list[AnalyzedCard] = []
    for card in selected.cards:
        analysis = analyze(card.ticker)
        # Never ship user-facing SPY as the benchmark name.
        thesis = analysis.thesis.replace("SPY", BENCHMARK_LABEL)
        invalidation = analysis.invalidation.replace("SPY", BENCHMARK_LABEL)
        cleaned = HostedCardAnalysis(
            call=analysis.call,
            confidence=analysis.confidence,
            thesis=thesis,
            evidence=analysis.evidence,
            invalidation=invalidation,
            risks=[r.replace("SPY", BENCHMARK_LABEL) for r in analysis.risks],
        )
        out.append(AnalyzedCard(card=card, analysis=cleaned))
    return out


def publish(
    store: HostedStore,
    *,
    selected: Slate,
    analyzed: list[AnalyzedCard],
    now: datetime,
) -> int | None:
    if len(analyzed) < slate.SLATE_SIZE:
        log.warning(
            "Refusing to publish: only %d analyzed card(s) (need %d).",
            len(analyzed),
            slate.SLATE_SIZE,
        )
        return None
    published = PublishedSlate(
        session_date=selected.session_date,
        selection_seed=selected.selection_seed,
        locks_at=locks_at_for(selected.session_date),
        published_at=now.astimezone(timezone.utc),
        cards=analyzed,
    )
    return store.publish_slate(published)


@dataclass
class Deps:
    """Injectable collaborators so unit tests never hit the network."""

    load_companies: Callable[[], list[Company]]
    analyze: Callable[[str], HostedCardAnalysis]
    refresh_prices: Callable[[], None] | None = None


def default_analyze(ticker: str) -> HostedCardAnalysis:
    """Live path: gather a thin evidence bundle and call analyze_hosted_card via API runner."""
    # Import lazily so dry-run / unit tests that inject analyze= never need Anthropic.
    from desk import analyst
    from desk.fetch import bundle, news as news_mod
    from desk.fetch.edgar import Edgar

    day = mc.last_completed_session(datetime.now(tz=timezone.utc))
    try:
        edgar = Edgar(config.SEC_USER_AGENT)
    except Exception:
        edgar = None

    def news_fn(t: str, since: date, until: date) -> list[dict]:
        return news_mod.company_news(t, since, until, config.FINNHUB_API_KEY)

    data = bundle.gather(
        ticker,
        day=day,
        filings_since=day,
        news_since=day,
        recent_closes=[],
        edgar=edgar,
        news=news_fn,
    )
    return hosted_analyst.analyze_hosted_card(
        ticker,
        data.data,
        allowed_urls=set(data.urls),
        runner=analyst.default_runner(),
    )


def run(
    *,
    now: datetime,
    store: HostedStore,
    price_conn,
    deps: Deps,
    dry_run: bool = False,
) -> NightlyResult:
    session = resolve_session(now)
    log.info(
        "Hosted nightly for session %s (dry_run=%s). %s",
        session.isoformat(),
        dry_run,
        DISCLAIMER,
    )

    settled = settle_prior_slate(store, price_conn=price_conn, now=now)

    if deps.refresh_prices is not None and not dry_run:
        deps.refresh_prices()

    companies = deps.load_companies()
    store.upsert_universe(companies, now)

    # Do not re-publish if this session already has a slate.
    existing = store.slate_by_session(session)
    if existing is not None:
        return NightlyResult(
            session_date=session,
            settled_prior=settled,
            published=False,
            slate_id=int(existing["id"]),
            reason="slate already published for session_date",
            dry_run=dry_run,
            tickers=[c["ticker"] for c in (existing.get("cards") or [])],
        )

    past = store.past_slates()
    last_completed = session  # prices should be fresh through the session we publish for
    selected = select_or_refuse(
        companies,
        session_date=session,
        past=past,
        last_completed=last_completed,
    )
    if selected is None:
        log.warning(
            "Fewer than %d valid companies remain; publishing no slate.",
            slate.SLATE_SIZE,
        )
        return NightlyResult(
            session_date=session,
            settled_prior=settled,
            published=False,
            slate_id=None,
            reason=f"fewer than {slate.SLATE_SIZE} valid companies",
            dry_run=dry_run,
        )

    analyzed = analyze_cards(selected, analyze=deps.analyze)
    slate_id = publish(store, selected=selected, analyzed=analyzed, now=now)
    if slate_id is None:
        return NightlyResult(
            session_date=session,
            settled_prior=settled,
            published=False,
            slate_id=None,
            reason="publish refused",
            dry_run=dry_run,
        )
    return NightlyResult(
        session_date=session,
        settled_prior=settled,
        published=True,
        slate_id=slate_id,
        reason="published",
        dry_run=dry_run,
        tickers=[a.card.ticker for a in analyzed],
    )


def _companies_from_sqlite(db_path: Path) -> list[Company]:
    conn = db.connect(db_path)
    try:
        return slate.companies_from_db(conn)
    finally:
        conn.close()


def _build_postgres_store(database_url: str) -> HostedStore:
    """Lazy Postgres adapter. Imported only when DATABASE_URL is set (not needed for dry-run)."""
    try:
        import psycopg  # type: ignore[import-not-found]
        from psycopg.rows import dict_row  # type: ignore[import-not-found]
        from psycopg.types.json import Jsonb  # type: ignore[import-not-found]
    except ImportError as e:  # pragma: no cover
        raise SystemExit(
            "psycopg is required when DATABASE_URL is set. "
            "Install with: uv pip install 'psycopg[binary]'"
        ) from e

    class PostgresStore:
        def __init__(self, url: str):
            self.url = url

        def _conn(self):
            return psycopg.connect(self.url, row_factory=dict_row)

        def latest_slate(self) -> dict[str, Any] | None:
            with self._conn() as conn:
                row = conn.execute(
                    "SELECT * FROM slates ORDER BY session_date DESC LIMIT 1"
                ).fetchone()
                if not row:
                    return None
                cards = conn.execute(
                    "SELECT * FROM slate_cards WHERE slate_id = %s ORDER BY ticker",
                    (row["id"],),
                ).fetchall()
                out = dict(row)
                out["cards"] = list(cards)
                return out

        def slate_by_session(self, session_date: date) -> dict[str, Any] | None:
            with self._conn() as conn:
                row = conn.execute(
                    "SELECT * FROM slates WHERE session_date = %s", (session_date,)
                ).fetchone()
                if not row:
                    return None
                cards = conn.execute(
                    "SELECT * FROM slate_cards WHERE slate_id = %s ORDER BY ticker",
                    (row["id"],),
                ).fetchall()
                out = dict(row)
                out["cards"] = list(cards)
                return out

        def past_slates(self, limit: int = 20) -> list[PastSlate]:
            with self._conn() as conn:
                rows = conn.execute(
                    "SELECT * FROM slates ORDER BY session_date DESC LIMIT %s", (limit,)
                ).fetchall()
                out: list[PastSlate] = []
                for row in rows:
                    cards = conn.execute(
                        "SELECT * FROM slate_cards WHERE slate_id = %s", (row["id"],)
                    ).fetchall()
                    out.append(
                        PastSlate(
                            session_date=row["session_date"],
                            cards=[
                                SlateCard(
                                    ticker=c["ticker"],
                                    name=c["ticker"],
                                    issuer_id=c["issuer_id"],
                                    sector=c["sector"],
                                    selection_bucket=c["selection_bucket"],
                                    selection_reason=c["selection_reason"],
                                )
                                for c in cards
                            ],
                        )
                    )
                return out

        def settlements_for(self, slate_id: int) -> dict[str, dict[str, float]]:
            with self._conn() as conn:
                rows = conn.execute(
                    "SELECT ticker, stock_return, sp500_return FROM settlements WHERE slate_id = %s",
                    (slate_id,),
                ).fetchall()
                return {
                    r["ticker"]: {
                        "stock_return": float(r["stock_return"]),
                        "sp500_return": float(r["sp500_return"]),
                    }
                    for r in rows
                }

        def upsert_settlement(
            self, slate_id: int, ticker: str, stock_return: float, sp500_return: float
        ) -> bool:
            with self._conn() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO settlements (slate_id, ticker, stock_return, sp500_return)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (slate_id, ticker) DO NOTHING
                    """,
                    (slate_id, ticker.upper(), stock_return, sp500_return),
                )
                conn.commit()
                return cur.rowcount > 0

        def list_players_with_picks(self, slate_id: int) -> list[dict[str, Any]]:
            with self._conn() as conn:
                rows = conn.execute(
                    """
                    SELECT player_id, ticker, choice, allocation_pct
                    FROM picks WHERE slate_id = %s
                    """,
                    (slate_id,),
                ).fetchall()
            by_player: dict[str, list[Pick]] = {}
            for r in rows:
                pid = str(r["player_id"])
                by_player.setdefault(pid, []).append(
                    Pick(
                        ticker=r["ticker"],
                        choice=r["choice"],
                        allocation_pct=int(r["allocation_pct"]),
                    )
                )
            return [{"player_id": pid, "picks": picks} for pid, picks in by_player.items()]

        def player_equity_before(self, player_id: str, session_date: date) -> dict[str, float]:
            with self._conn() as conn:
                row = conn.execute(
                    """
                    SELECT you_value, claude_value, sp500_value
                    FROM equity_daily
                    WHERE player_id = %s AND session_date < %s
                    ORDER BY session_date DESC LIMIT 1
                    """,
                    (player_id, session_date),
                ).fetchone()
            if not row:
                bal = hosted_game.starting_balances()
                return {"you": bal.you, "claude": bal.claude, "sp500": bal.sp500}
            return {
                "you": float(row["you_value"]),
                "claude": float(row["claude_value"]),
                "sp500": float(row["sp500_value"]),
            }

        def player_streak(self, player_id: str) -> hosted_game.StreakState:
            with self._conn() as conn:
                row = conn.execute(
                    "SELECT current, best, last_played_session FROM streaks WHERE player_id = %s",
                    (player_id,),
                ).fetchone()
            if not row:
                return hosted_game.StreakState()
            return hosted_game.StreakState(
                current=int(row["current"]),
                best=int(row["best"]),
                last_played_session=row["last_played_session"],
            )

        def save_equity_and_streak(
            self,
            player_id: str,
            session_date: date,
            settlement: hosted_game.DaySettlement,
        ) -> None:
            week = season_week(session_date)
            with self._conn() as conn:
                conn.execute(
                    """
                    INSERT INTO equity_daily (
                        player_id, session_date, season_week,
                        you_value, claude_value, sp500_value,
                        benchmark_remainder_pct, played
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (player_id, session_date) DO UPDATE SET
                        you_value = EXCLUDED.you_value,
                        claude_value = EXCLUDED.claude_value,
                        sp500_value = EXCLUDED.sp500_value,
                        benchmark_remainder_pct = EXCLUDED.benchmark_remainder_pct,
                        played = EXCLUDED.played
                    """,
                    (
                        player_id,
                        session_date,
                        week,
                        settlement.balances.you,
                        settlement.balances.claude,
                        settlement.balances.sp500,
                        settlement.remainder_pct,
                        settlement.played,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO streaks (player_id, current, best, last_played_session)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (player_id) DO UPDATE SET
                        current = EXCLUDED.current,
                        best = EXCLUDED.best,
                        last_played_session = EXCLUDED.last_played_session
                    """,
                    (
                        player_id,
                        settlement.streak.current,
                        settlement.streak.best,
                        settlement.streak.last_played_session,
                    ),
                )
                conn.commit()

        def publish_slate(self, published: PublishedSlate) -> int | None:
            if len(published.cards) < slate.SLATE_SIZE:
                return None
            with self._conn() as conn:
                existing = conn.execute(
                    "SELECT id FROM slates WHERE session_date = %s",
                    (published.session_date,),
                ).fetchone()
                if existing:
                    return int(existing["id"])
                row = conn.execute(
                    """
                    INSERT INTO slates (session_date, published_at, locks_at, selection_seed)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        published.session_date,
                        published.published_at,
                        published.locks_at,
                        published.selection_seed,
                    ),
                ).fetchone()
                assert row is not None
                sid = int(row["id"])
                for a in published.cards:
                    conn.execute(
                        """
                        INSERT INTO slate_cards (
                            slate_id, ticker, issuer_id, sector, selection_bucket,
                            selection_reason, claude_call, thesis, evidence_json,
                            invalidation, confidence
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            sid,
                            a.card.ticker,
                            a.card.issuer_id,
                            a.card.sector,
                            a.card.selection_bucket,
                            a.card.selection_reason,
                            a.analysis.call,
                            a.analysis.thesis,
                            Jsonb([e.model_dump() for e in a.analysis.evidence]),
                            a.analysis.invalidation,
                            a.analysis.confidence,
                        ),
                    )
                conn.commit()
                return sid

        def upsert_universe(self, companies: list[Company], now: datetime) -> None:
            with self._conn() as conn:
                for c in companies:
                    conn.execute(
                        """
                        INSERT INTO universe_companies
                            (ticker, issuer_id, name, sector, market_cap, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (ticker) DO UPDATE SET
                            issuer_id = EXCLUDED.issuer_id,
                            name = EXCLUDED.name,
                            sector = EXCLUDED.sector,
                            market_cap = EXCLUDED.market_cap,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (c.ticker, c.issuer_id, c.name, c.sector, c.market_cap, now),
                    )
                conn.commit()

    return PostgresStore(database_url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Offline run: in-memory store, hold analyzer, no Postgres/Anthropic.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=config.DB_PATH,
        help="Local SQLite desk.db used for prices / universe profiles.",
    )
    parser.add_argument(
        "--now",
        type=str,
        default=None,
        help="ISO timestamp override (timezone-aware), for tests / replays.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    now = (
        datetime.fromisoformat(args.now)
        if args.now
        else datetime.now(tz=timezone.utc)
    )
    if now.tzinfo is None:
        raise SystemExit("--now must include a timezone offset")

    dry_run = bool(args.dry_run)
    database_url = os.environ.get("DATABASE_URL", "").strip()

    if dry_run or not database_url:
        if not dry_run and not database_url:
            log.warning("DATABASE_URL unset; forcing dry-run (in-memory store).")
            dry_run = True
        store: HostedStore = MemoryStore()
        analyze = hold_analysis
    else:
        os.environ.setdefault("STOCK_DESK_CLAUDE_RUNNER", "api")
        store = _build_postgres_store(database_url)
        analyze = default_analyze

    price_conn = db.connect(args.db if args.db.exists() else ":memory:")

    def load_companies() -> list[Company]:
        if args.db.exists():
            return _companies_from_sqlite(args.db)
        return []

    deps = Deps(load_companies=load_companies, analyze=analyze)
    result = run(
        now=now, store=store, price_conn=price_conn, deps=deps, dry_run=dry_run
    )
    price_conn.close()

    payload = {
        "session_date": result.session_date.isoformat() if result.session_date else None,
        "settled_prior": result.settled_prior,
        "published": result.published,
        "slate_id": result.slate_id,
        "reason": result.reason,
        "dry_run": result.dry_run,
        "tickers": result.tickers,
        "benchmark": BENCHMARK_LABEL,
        "disclaimer": DISCLAIMER,
    }
    print(json.dumps(payload, indent=2))
    # Clean refusal (<5 companies) is success; only hard failures should be non-zero.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
