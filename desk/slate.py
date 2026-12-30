"""Daily 5-stock S&P 500 slate for the hosted game.

Hard constraints (never relaxed):
1. Exactly 5 companies, or refuse to publish.
2. 10 NYSE-session cooldown by ticker and by issuer_id (CIK).
3. At most one ticker per issuer_id on the slate and across the cooldown window
   (dual share-class dedupe: GOOG/GOOGL, FOX/FOXA, NWS/NWSA).
4. At most 2 companies per sector; unknown/missing sector is excluded so unknowns
   cannot bypass diversity.
5. Fresh prices through the last completed NYSE session before `session_date`.

Target bucket mix: 2 catalysts + 2 screener signals + 1 large-cap anchor, with
deterministic fallback across remaining eligible names. Re-running with the same
inputs and `session_date` yields the same slate and reasons.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from desk import db
from desk import market_calendar as mc

SLATE_SIZE = 5
COOLDOWN_SESSIONS = 10
MAX_PER_SECTOR = 2
ANCHOR_POOL_SIZE = 50

Bucket = Literal["catalyst", "screener", "anchor", "fallback"]

BUCKET_TARGETS: list[tuple[Bucket, int]] = [
    ("catalyst", 2),
    ("screener", 2),
    ("anchor", 1),
]


@dataclass(frozen=True)
class Company:
    """One S&P 500 name with the metadata the selector needs. Tests inject these; no network."""

    ticker: str
    name: str
    issuer_id: str
    sector: str
    market_cap: float
    price_as_of: date
    # Optional ranking inputs (higher = more preferred within a bucket).
    catalyst_score: float = 0.0
    screener_score: float = 0.0
    has_catalyst: bool = False
    has_screener: bool = False


@dataclass(frozen=True)
class SlateCard:
    ticker: str
    name: str
    issuer_id: str
    sector: str
    selection_bucket: Bucket
    selection_reason: str


@dataclass(frozen=True)
class Slate:
    session_date: date
    selection_seed: int
    cards: tuple[SlateCard, ...]


@dataclass
class PastSlate:
    """A previously published slate, used only for cooldown / dual-class memory."""

    session_date: date
    cards: list[SlateCard] = field(default_factory=list)


class SlateError(ValueError):
    """Cannot publish a valid 5-stock slate under the hard constraints."""


def selection_seed(session_date: date) -> int:
    """Stable integer seed derived only from the session date."""
    digest = hashlib.sha256(session_date.isoformat().encode()).hexdigest()
    return int(digest[:16], 16)


def cooldown_sessions(session_date: date, n: int = COOLDOWN_SESSIONS) -> list[date]:
    """The `n` NYSE sessions strictly before `session_date`."""
    if not mc.is_trading_day(session_date):
        raise ValueError(f"{session_date.isoformat()} is not an NYSE session.")
    days = mc.sessions(date(2015, 1, 1), session_date)
    # sessions() is inclusive of session_date when it is a trading day.
    prior = [d for d in days if d < session_date]
    return prior[-n:] if n else []


# Placeholder labels that mean "no real sector" — excluded so they cannot bypass the ≤2 cap.
_UNKNOWN_SECTORS = frozenset({"unknown", "n/a", "na", "none"})


def _normalize_sector(sector: str | None) -> str | None:
    """Return a displayable sector, or None when missing / a known placeholder.

    Placeholders are matched case-insensitively (`Unknown`, `N/A`, `None`, …). Valid sectors keep
    their trimmed casing for cards; counting uses `_sector_key` so mixed case cannot bypass the cap.
    """
    if sector is None:
        return None
    cleaned = sector.strip()
    if not cleaned or cleaned.casefold() in _UNKNOWN_SECTORS:
        return None
    return cleaned


def _sector_key(sector: str) -> str:
    """Case-insensitive key for the ≤2-per-sector hard cap."""
    return sector.strip().casefold()


def eligible_companies(
    companies: list[Company],
    *,
    session_date: date,
    past_slates: list[PastSlate],
    last_completed_session: date,
) -> list[Company]:
    """Apply freshness, unknown-sector, cooldown, and dual-class filters."""
    blocked_tickers: set[str] = set()
    blocked_issuers: set[str] = set()
    window = set(cooldown_sessions(session_date))
    for past in past_slates:
        if past.session_date not in window:
            continue
        for card in past.cards:
            blocked_tickers.add(card.ticker.upper())
            blocked_issuers.add(card.issuer_id)

    out: list[Company] = []
    for c in companies:
        ticker = c.ticker.strip().upper()
        sector = _normalize_sector(c.sector)
        if sector is None:
            continue
        if not c.issuer_id or not str(c.issuer_id).strip():
            continue
        if c.price_as_of < last_completed_session:
            continue
        if ticker in blocked_tickers or c.issuer_id in blocked_issuers:
            continue
        out.append(
            Company(
                ticker=ticker,
                name=c.name,
                issuer_id=str(c.issuer_id).strip(),
                sector=sector,
                market_cap=c.market_cap,
                price_as_of=c.price_as_of,
                catalyst_score=c.catalyst_score,
                screener_score=c.screener_score,
                has_catalyst=c.has_catalyst,
                has_screener=c.has_screener,
            )
        )
    return out


def _reason_for(company: Company, bucket: Bucket) -> str:
    if bucket == "catalyst":
        return f"Recent catalyst for {company.name}"
    if bucket == "screener":
        return f"Screener signal for {company.name}"
    if bucket == "anchor":
        return f"Large-cap anchor: {company.name}"
    return f"Eligible fill for {company.name}"


def _bucket_pool(eligible: list[Company], bucket: Bucket) -> list[Company]:
    if bucket == "catalyst":
        return [c for c in eligible if c.has_catalyst]
    if bucket == "screener":
        return [c for c in eligible if c.has_screener]
    if bucket == "anchor":
        ranked = sorted(eligible, key=lambda c: (-c.market_cap, c.ticker))
        return ranked[:ANCHOR_POOL_SIZE]
    return list(eligible)


def _sort_key(company: Company, bucket: Bucket, tie: float) -> tuple:
    """Deterministic within a seed: score first, then a pre-drawn shuffle key, then ticker."""
    if bucket == "catalyst":
        return (-company.catalyst_score, tie, company.ticker)
    if bucket == "screener":
        return (-company.screener_score, tie, company.ticker)
    if bucket == "anchor":
        return (-company.market_cap, tie, company.ticker)
    return (tie, company.ticker)

def _can_add(
    company: Company,
    *,
    chosen: list[Company],
    sector_counts: dict[str, int],
) -> bool:
    if any(c.ticker == company.ticker for c in chosen):
        return False
    if any(c.issuer_id == company.issuer_id for c in chosen):
        return False
    if sector_counts.get(_sector_key(company.sector), 0) >= MAX_PER_SECTOR:
        return False
    return True


def select_slate(
    companies: list[Company],
    *,
    session_date: date,
    past_slates: list[PastSlate],
    last_completed_session: date,
) -> Slate | None:
    """Build today's 5-stock slate, or return None when fewer than 5 valid names remain.

    Never relaxes cooldown, dual-class, sector, or freshness rules. A short bucket falls
    back across other eligible companies while those hard constraints stay in force.
    """
    if not mc.is_trading_day(session_date):
        raise ValueError(f"{session_date.isoformat()} is not an NYSE session.")

    seed = selection_seed(session_date)
    rng = random.Random(seed)
    eligible = eligible_companies(
        companies,
        session_date=session_date,
        past_slates=past_slates,
        last_completed_session=last_completed_session,
    )
    if len(eligible) < SLATE_SIZE:
        return None

    # One shuffle key per ticker for the whole run so re-sorts stay reproducible.
    ties = {c.ticker: rng.random() for c in sorted(eligible, key=lambda c: c.ticker)}
    chosen: list[Company] = []
    buckets: list[Bucket] = []
    sector_counts: dict[str, int] = {}

    def try_take(pool: list[Company], bucket: Bucket) -> bool:
        ordered = sorted(pool, key=lambda c: _sort_key(c, bucket, ties[c.ticker]))
        for company in ordered:
            if not _can_add(company, chosen=chosen, sector_counts=sector_counts):
                continue
            chosen.append(company)
            buckets.append(bucket)
            key = _sector_key(company.sector)
            sector_counts[key] = sector_counts.get(key, 0) + 1
            return True
        return False
    for bucket, target in BUCKET_TARGETS:
        for _ in range(target):
            if len(chosen) >= SLATE_SIZE:
                break
            pool = _bucket_pool(eligible, bucket)
            if try_take(pool, bucket):
                continue
            # Deterministic fallback: remaining eligible under hard constraints.
            if not try_take(eligible, "fallback"):
                break

    while len(chosen) < SLATE_SIZE:
        if not try_take(eligible, "fallback"):
            break

    if len(chosen) < SLATE_SIZE:
        return None

    # Stable card order for the published slate: original selection order.
    cards = tuple(
        SlateCard(
            ticker=c.ticker,
            name=c.name,
            issuer_id=c.issuer_id,
            sector=c.sector,
            selection_bucket=b,
            selection_reason=_reason_for(c, b),
        )
        for c, b in zip(chosen, buckets)
    )
    return Slate(session_date=session_date, selection_seed=seed, cards=cards)


def companies_from_db(
    conn,
    *,
    catalyst_tickers: set[str] | None = None,
    screener_scores: dict[str, float] | None = None,
    catalyst_scores: dict[str, float] | None = None,
) -> list[Company]:
    """Build selector inputs from cached universe profiles + last stored price date.

    Ranking signals (catalyst / screener) are supplied by the caller so unit tests never hit
    the network. Tickers without sector, issuer_id, market_cap, or any price row are omitted.
    """
    catalyst_tickers = catalyst_tickers or set()
    screener_scores = screener_scores or {}
    catalyst_scores = catalyst_scores or {}
    out: list[Company] = []
    for row in db.universe_company_profiles(conn):
        sector = _normalize_sector(row.get("sector"))
        issuer_id = row.get("issuer_id")
        market_cap = row.get("market_cap")
        if sector is None or not issuer_id or market_cap is None:
            continue
        price_as_of = db.last_price_date(conn, row["ticker"])
        if price_as_of is None:
            continue
        ticker = row["ticker"]
        out.append(
            Company(
                ticker=ticker,
                name=row["name"],
                issuer_id=str(issuer_id),
                sector=sector,
                market_cap=float(market_cap),
                price_as_of=price_as_of,
                catalyst_score=float(catalyst_scores.get(ticker, 0.0)),
                screener_score=float(screener_scores.get(ticker, 0.0)),
                has_catalyst=ticker in catalyst_tickers or ticker in catalyst_scores,
                has_screener=ticker in screener_scores,
            )
        )
    return out
