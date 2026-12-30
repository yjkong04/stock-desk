"""Storage for the hosted game's nightly job: Postgres in production, memory for dry runs and tests.

Each slate's settlement (returns, every player's equity and streak) is written in one transaction,
so a slate with settlement rows is fully settled and a retry never applies it twice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol, cast

from desk import config, hosted_game, slate
from desk.hosted_analyst import HostedCardAnalysis
from desk.hosted_game import Balances, Choice, DaySettlement, Pick, StreakState
from desk.slate import PastSlate, SlateCard

SCHEMA_PATH = config.ROOT / "db" / "hosted_schema.sql"


@dataclass(frozen=True)
class AnalyzedCard:
    card: SlateCard
    analysis: HostedCardAnalysis


@dataclass(frozen=True)
class PublishedSlate:
    session_date: date
    selection_seed: int
    locks_at: datetime
    published_at: datetime
    cards: list[AnalyzedCard]


@dataclass(frozen=True)
class StoredSlate:
    id: int
    session_date: date
    calls: dict[str, Choice]  # ticker -> Claude's call


@dataclass(frozen=True)
class PlayerState:
    """One player to settle. Empty `picks` means the player missed this session."""

    player_id: str
    picks: list[Pick]
    balances: Balances
    streak: StreakState


@dataclass(frozen=True)
class Profile:
    ticker: str
    issuer_id: str
    name: str
    sector: str
    market_cap: float
    updated_at: datetime


def season_week(session_date: date) -> str:
    """ISO week label (weeks start Monday), e.g. 2026-W01."""
    iso = session_date.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


class HostedStore(Protocol):
    def slate_id_for(self, session_date: date) -> int | None: ...
    def unsettled_slates(self) -> list[StoredSlate]: ...
    def past_slates(self, since: date) -> list[PastSlate]: ...
    def players_to_settle(self, stored: StoredSlate) -> list[PlayerState]: ...
    def save_settlement(self, stored: StoredSlate, stock_returns: dict[str, float], sp500_return: float,
                        results: dict[str, DaySettlement]) -> bool: ...
    def publish_slate(self, published: PublishedSlate) -> int | None: ...
    def universe(self) -> dict[str, Profile]: ...
    def upsert_universe(self, profiles: list[Profile]) -> None: ...


def _check_size(published: PublishedSlate) -> None:
    if len(published.cards) != slate.SLATE_SIZE:
        raise ValueError(f"A slate needs exactly {slate.SLATE_SIZE} cards, got {len(published.cards)}.")


@dataclass
class MemoryStore:
    """In-memory store with the same contract as PostgresStore."""

    slates: dict[int, PublishedSlate] = field(default_factory=dict)
    settlements: dict[int, dict[str, tuple[float, float]]] = field(default_factory=dict)
    picks: dict[tuple[str, int], list[Pick]] = field(default_factory=dict)
    equity: dict[tuple[str, date], DaySettlement] = field(default_factory=dict)
    streaks: dict[str, StreakState] = field(default_factory=dict)
    profiles: dict[str, Profile] = field(default_factory=dict)

    def slate_id_for(self, session_date: date) -> int | None:
        return next((i for i, s in self.slates.items() if s.session_date == session_date), None)

    def unsettled_slates(self) -> list[StoredSlate]:
        out = [StoredSlate(i, s.session_date, {a.card.ticker: a.analysis.call for a in s.cards})
               for i, s in self.slates.items() if i not in self.settlements]
        return sorted(out, key=lambda s: s.session_date)

    def past_slates(self, since: date) -> list[PastSlate]:
        return [PastSlate(s.session_date, [a.card for a in s.cards])
                for s in self.slates.values() if s.session_date >= since]

    def players_to_settle(self, stored: StoredSlate) -> list[PlayerState]:
        latest: dict[str, DaySettlement] = {}
        for (pid, day), row in sorted(self.equity.items(), key=lambda kv: kv[0][1]):
            if day < stored.session_date:
                latest[pid] = row
        picks = {pid: p for (pid, sid), p in self.picks.items() if sid == stored.id}
        return [PlayerState(pid, picks.get(pid, []),
                            latest[pid].balances if pid in latest else hosted_game.starting_balances(),
                            self.streaks.get(pid, StreakState()))
                for pid in sorted(set(latest) | set(picks))]

    def save_settlement(self, stored: StoredSlate, stock_returns: dict[str, float], sp500_return: float,
                        results: dict[str, DaySettlement]) -> bool:
        if stored.id in self.settlements:
            return False
        self.settlements[stored.id] = {t: (r, sp500_return) for t, r in stock_returns.items()}
        for pid, result in results.items():
            self.equity[(pid, stored.session_date)] = result
            self.streaks[pid] = result.streak
        return True

    def publish_slate(self, published: PublishedSlate) -> int | None:
        _check_size(published)
        if self.slate_id_for(published.session_date) is not None:
            return None
        sid = len(self.slates) + 1
        self.slates[sid] = published
        return sid

    def universe(self) -> dict[str, Profile]:
        return dict(self.profiles)

    def upsert_universe(self, profiles: list[Profile]) -> None:
        self.profiles.update({p.ticker: p for p in profiles})


class PostgresStore:
    """One autocommit connection; every multi-statement write runs in an explicit transaction."""

    def __init__(self, url: str):
        import psycopg
        from psycopg.rows import dict_row

        self.conn: Any = psycopg.connect(url, autocommit=True, row_factory=cast(Any, dict_row),
                                         prepare_threshold=None)

    def close(self) -> None:
        self.conn.close()

    def apply_schema(self) -> None:
        with self.conn.transaction():
            self.conn.execute(SCHEMA_PATH.read_text())

    def _all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        return list(self.conn.execute(sql, params).fetchall())

    def slate_id_for(self, session_date: date) -> int | None:
        rows = self._all("SELECT id FROM slates WHERE session_date = %s", (session_date,))
        return int(rows[0]["id"]) if rows else None

    def unsettled_slates(self) -> list[StoredSlate]:
        rows = self._all(
            "SELECT s.id, s.session_date, c.ticker, c.claude_call FROM slates s "
            "JOIN slate_cards c ON c.slate_id = s.id "
            "WHERE NOT EXISTS (SELECT 1 FROM settlements x WHERE x.slate_id = s.id) "
            "ORDER BY s.session_date, c.ticker")
        out: dict[int, StoredSlate] = {}
        for r in rows:
            stored = out.setdefault(r["id"], StoredSlate(int(r["id"]), r["session_date"], {}))
            stored.calls[r["ticker"]] = r["claude_call"]
        return list(out.values())

    def past_slates(self, since: date) -> list[PastSlate]:
        rows = self._all(
            "SELECT s.session_date, c.ticker, c.issuer_id, c.sector, c.selection_bucket, c.selection_reason "
            "FROM slates s JOIN slate_cards c ON c.slate_id = s.id WHERE s.session_date >= %s", (since,))
        out: dict[date, PastSlate] = {}
        for r in rows:
            out.setdefault(r["session_date"], PastSlate(r["session_date"])).cards.append(SlateCard(
                ticker=r["ticker"], name=r["ticker"], issuer_id=r["issuer_id"], sector=r["sector"],
                selection_bucket=r["selection_bucket"], selection_reason=r["selection_reason"]))
        return list(out.values())

    def players_to_settle(self, stored: StoredSlate) -> list[PlayerState]:
        picks: dict[str, list[Pick]] = {}
        for r in self._all("SELECT player_id, ticker, choice, allocation_pct FROM picks "
                           "WHERE slate_id = %s ORDER BY ticker", (stored.id,)):
            picks.setdefault(str(r["player_id"]), []).append(Pick(r["ticker"], r["choice"], r["allocation_pct"]))
        rows = self._all(
            "WITH latest AS (SELECT DISTINCT ON (player_id) player_id, you_value, claude_value, sp500_value "
            "  FROM equity_daily WHERE session_date < %s ORDER BY player_id, session_date DESC), "
            "ids AS (SELECT player_id FROM latest UNION SELECT player_id FROM picks WHERE slate_id = %s) "
            "SELECT ids.player_id, l.you_value, l.claude_value, l.sp500_value, "
            "  k.current, k.best, k.last_played_session "
            "FROM ids LEFT JOIN latest l USING (player_id) LEFT JOIN streaks k USING (player_id) "
            "ORDER BY ids.player_id", (stored.session_date, stored.id))
        out = []
        for r in rows:
            pid = str(r["player_id"])
            balances = (hosted_game.starting_balances() if r["you_value"] is None
                        else Balances(r["you_value"], r["claude_value"], r["sp500_value"]))
            streak = (StreakState() if r["current"] is None
                      else StreakState(r["current"], r["best"], r["last_played_session"]))
            out.append(PlayerState(pid, picks.get(pid, []), balances, streak))
        return out

    def save_settlement(self, stored: StoredSlate, stock_returns: dict[str, float], sp500_return: float,
                        results: dict[str, DaySettlement]) -> bool:
        day = stored.session_date
        week = season_week(day)
        with self.conn.transaction(), self.conn.cursor() as cur:
            # Serialize concurrent settlers on the slate row, then re-check.
            cur.execute("SELECT id FROM slates WHERE id = %s FOR UPDATE", (stored.id,))
            if cur.execute("SELECT 1 FROM settlements WHERE slate_id = %s LIMIT 1", (stored.id,)).fetchone():
                return False
            cur.executemany(
                "INSERT INTO settlements (slate_id, ticker, stock_return, sp500_return) VALUES (%s, %s, %s, %s)",
                [(stored.id, t, r, sp500_return) for t, r in stock_returns.items()])
            cur.executemany(
                "INSERT INTO equity_daily (player_id, session_date, season_week, you_value, claude_value, "
                "sp500_value, benchmark_remainder_pct, played) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [(pid, day, week, r.balances.you, r.balances.claude, r.balances.sp500, r.remainder_pct, r.played)
                 for pid, r in results.items()])
            cur.executemany(
                "INSERT INTO streaks (player_id, current, best, last_played_session) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (player_id) DO UPDATE SET current = EXCLUDED.current, best = EXCLUDED.best, "
                "last_played_session = EXCLUDED.last_played_session",
                [(pid, r.streak.current, r.streak.best, r.streak.last_played_session) for pid, r in results.items()])
        return True

    def publish_slate(self, published: PublishedSlate) -> int | None:
        from psycopg.types.json import Jsonb

        _check_size(published)
        with self.conn.transaction(), self.conn.cursor() as cur:
            row = cur.execute(
                "INSERT INTO slates (session_date, published_at, locks_at, selection_seed) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (session_date) DO NOTHING RETURNING id",
                (published.session_date, published.published_at, published.locks_at,
                 published.selection_seed)).fetchone()
            if row is None:
                return None
            sid = int(row["id"])
            cur.executemany(
                "INSERT INTO slate_cards (slate_id, ticker, issuer_id, sector, selection_bucket, selection_reason, "
                "claude_call, thesis, evidence_json, invalidation, confidence, "
                "risks_json) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(sid, a.card.ticker, a.card.issuer_id, a.card.sector, a.card.selection_bucket,
                  a.card.selection_reason, a.analysis.call, a.analysis.thesis,
                  Jsonb([e.model_dump() for e in a.analysis.evidence]), a.analysis.invalidation,
                  a.analysis.confidence, Jsonb(a.analysis.risks)) for a in published.cards])
        return sid

    def universe(self) -> dict[str, Profile]:
        rows = self._all("SELECT ticker, issuer_id, name, sector, market_cap, updated_at FROM universe_companies")
        return {r["ticker"]: Profile(**r) for r in rows}

    def upsert_universe(self, profiles: list[Profile]) -> None:
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO universe_companies (ticker, issuer_id, name, sector, market_cap, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (ticker) DO UPDATE SET "
                "issuer_id = EXCLUDED.issuer_id, name = EXCLUDED.name, sector = EXCLUDED.sector, "
                "market_cap = EXCLUDED.market_cap, updated_at = EXCLUDED.updated_at",
                [(p.ticker, p.issuer_id, p.name, p.sector, p.market_cap, p.updated_at) for p in profiles])
