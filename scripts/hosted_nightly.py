#!/usr/bin/env python3
"""Hosted-game nightly job, run after the NYSE close and before the next open.

1. Settle every slate whose exit open has happened, oldest first.
2. Refresh company profiles and prices.
3. Select five companies for the next session, get Claude's call on each, and publish atomically.

The slate's `session_date` is the upcoming session and picks lock at its open. Settlement and
selection math live in `desk/hosted_game.py` and `desk/slate.py`.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desk import analyst, clock, config, db, hosted_analyst, hosted_game, hosted_market, slate  # noqa: E402
from desk import market_calendar as mc  # noqa: E402
from desk.hosted_analyst import Evidence, HostedCardAnalysis  # noqa: E402
from desk.hosted_game import DaySettlement, Pick  # noqa: E402
from desk.hosted_store import (AnalyzedCard, HostedStore, MemoryStore, PostgresStore,  # noqa: E402
                               PublishedSlate, StoredSlate)
from desk.slate import Company  # noqa: E402

log = logging.getLogger("hosted_nightly")

DISCLAIMER = "Paper-trading experiment with simulated money. Not investment advice."
BENCHMARK_LABEL = hosted_game.BENCHMARK_LABEL
_BENCHMARK_TICKER = re.compile(rf"(?<![A-Za-z])\$?{re.escape(config.BENCHMARK)}(?![A-Za-z])")


@dataclass
class Deps:
    load_companies: Callable[[date], list[Company]]  # last completed session -> candidates
    analyze: Callable[[str], HostedCardAnalysis]
    load_settlement_prices: Callable[[list[str], date, date], None] = lambda tickers, first, day: None
    now: Callable[[], datetime] | None = None  # re-read before publishing; None reuses run()'s `now`


@dataclass
class NightlyResult:
    session_date: str
    locks_at: str
    published: bool = False
    slate_id: int | None = None
    reason: str = ""
    tickers: list[str] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)
    deferred: str | None = None


def resolve_session(now: datetime) -> date:
    """The session a slate published now is for: the one after the last completed session."""
    return mc.next_trading_day(mc.last_completed_session(now))


def locks_at_for(session_date: date) -> datetime:
    """Picks lock at the open where settlement starts."""
    return mc.session_open(session_date)


def settle_slate(store: HostedStore, price_conn, stored: StoredSlate) -> bool:
    """Settle one slate for everyone in the game. Raises ValueError before writing if a price is missing."""
    day = stored.session_date
    exit_day = mc.next_trading_day(day)
    tickers = sorted(stored.calls)
    bench = hosted_game.sp500_return(price_conn, day, exit_day)
    returns = {t: hosted_game.open_to_open_return(price_conn, t, day, exit_day) for t in tickers}
    claude = hosted_game.default_claude_picks(tickers, stored.calls)
    results: dict[str, DaySettlement] = {}
    for p in store.players_to_settle(stored):
        if p.picks:
            results[p.player_id] = hosted_game.settle_day(
                price_conn, session_date=day, balances=p.balances, you_picks=p.picks, claude_picks=claude,
                slate_tickers=tickers, streak=p.streak)
        else:
            results[p.player_id] = hosted_game.missed_day(
                price_conn, session_date=day, balances=p.balances, streak=p.streak)
    saved = store.save_settlement(stored, returns, bench, results)
    log.info("Slate %s %s (%d player(s)).", day, "settled" if saved else "was already settled", len(results))
    return saved


def settle_due(store: HostedStore, price_conn, deps: Deps, day: date) -> tuple[list[str], str | None]:
    """Settle due slates in order. A missing price defers that slate and every later one, because
    balances compound and no return may be invented."""
    due = [s for s in store.unsettled_slates() if mc.next_trading_day(s.session_date) <= day]
    if not due:
        return [], None
    deps.load_settlement_prices(sorted({t for s in due for t in s.calls}), due[0].session_date, day)
    settled: list[str] = []
    for stored in due:
        try:
            if settle_slate(store, price_conn, stored):
                settled.append(stored.session_date.isoformat())
        except hosted_game.AllocationError:
            raise
        except ValueError as e:
            message = clean_text(str(e))
            log.error("Settlement of %s deferred: %s", stored.session_date, message)
            return settled, f"{stored.session_date.isoformat()}: {message}"
    return settled, None


def clean_text(text: str) -> str:
    return _BENCHMARK_TICKER.sub(BENCHMARK_LABEL, text)


def hold_analysis(ticker: str, why: str) -> HostedCardAnalysis:
    return HostedCardAnalysis(
        call="hold", confidence="low", thesis=f"{why} This slice tracks the {BENCHMARK_LABEL}.", evidence=[],
        invalidation=f"No directional call on {ticker}, so there is nothing to invalidate.", risks=[])


def analyze_cards(selected: slate.Slate, analyze: Callable[[str], HostedCardAnalysis]) -> list[AnalyzedCard]:
    """An invalid answer becomes a hold. API failures (ClaudeError) abort the run so it can be retried."""
    out = []
    for card in selected.cards:
        try:
            a = analyze(card.ticker)
        except analyst.AnalysisError as e:
            log.warning("No valid analysis for %s: %s", card.ticker, e)
            a = hold_analysis(card.ticker, "Claude did not return an answer that passed the grounding checks.")
        out.append(AnalyzedCard(card, HostedCardAnalysis(
            call=a.call, confidence=a.confidence, thesis=clean_text(a.thesis),
            invalidation=clean_text(a.invalidation), risks=[clean_text(r) for r in a.risks],
            evidence=[Evidence(url=e.url, claim=clean_text(e.claim)) for e in a.evidence
                      if e.url.startswith(("https://", "http://"))])))
    return out


def run(*, now: datetime, store: HostedStore, price_conn, deps: Deps) -> NightlyResult:
    day = mc.last_completed_session(now)
    session = resolve_session(now)
    locks_at = locks_at_for(session)
    result = NightlyResult(session.isoformat(), locks_at.isoformat())

    result.settled, result.deferred = settle_due(store, price_conn, deps, day)

    result.slate_id = store.slate_id_for(session)
    if result.slate_id is not None:
        result.reason = "slate already published for session_date"
        return result
    if now >= locks_at:
        result.reason = "session already opened; publishing waits for the close"
        return result

    companies = deps.load_companies(day)
    past = store.past_slates(slate.cooldown_sessions(session)[0])
    selected = slate.select_slate(companies, session_date=session, past_slates=past, last_completed_session=day)
    if selected is None:
        result.reason = f"fewer than {slate.SLATE_SIZE} valid companies"
        log.warning("%s (%d loaded); publishing no slate.", result.reason, len(companies))
        return result

    cards = analyze_cards(selected, deps.analyze)
    published_at = deps.now() if deps.now else now
    if published_at >= locks_at:
        result.reason = "session opened during analysis; slate not published"
        return result
    result.slate_id = store.publish_slate(PublishedSlate(session, selected.selection_seed, locks_at,
                                                         published_at, cards))
    if result.slate_id is None:
        result.slate_id = store.slate_id_for(session)
        result.reason = "slate already published for session_date"
        return result
    result.published, result.reason = True, "published"
    result.tickers = [c.card.ticker for c in cards]
    log.info("Published slate %s: %s", session, ", ".join(result.tickers))
    return result


# --- offline dry run ---------------------------------------------------------
DRY_RUN_NOW = "2025-12-17T23:00:00+00:00"
_DRY_SECTORS = ["Technology", "Healthcare", "Financial Services", "Energy", "Industrials", "Utilities"]


def dry_run_world(now: datetime) -> tuple[MemoryStore, object, Deps]:
    """Synthetic companies, prices and one player, so the whole pipeline runs offline."""
    day = mc.last_completed_session(now)
    days = mc.sessions(day - timedelta(days=10), day)
    tickers = [f"DEMO{i:02d}" for i in range(24)]
    conn = db.connect(":memory:")
    rows = []
    for i, t in enumerate([config.BENCHMARK, *tickers]):
        for n, d in enumerate(days):
            price = 100.0 * (1 + 0.002 * ((i % 7) - 2)) ** n
            rows.append({"ticker": t, "date": d.isoformat(), "open": price, "close": price, "source": "synthetic"})
    db.upsert_prices(conn, rows)

    url = "https://example.com/dry-run"

    def runner(prompt: str, schema: dict | None) -> str:
        return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "",
                           "structured_output": {
                               "call": "beat", "confidence": "low", "thesis": "Synthetic dry-run thesis.",
                               "evidence": [{"url": url, "claim": "Synthetic dry-run evidence."}],
                               "invalidation": f"The stock trails the {BENCHMARK_LABEL} by the next open.",
                               "risks": []}})

    def analyze(t: str) -> HostedCardAnalysis:
        return hosted_analyst.analyze_hosted_card(
            t, {"news": [{"headline": "Synthetic", "url": url}]}, allowed_urls={url}, runner=runner)

    def load(as_of: date) -> list[Company]:
        return [Company(t, f"Demo Company {i}", f"demo-{i}", _DRY_SECTORS[i % 6], 1e11 - i * 1e9, as_of,
                        screener_score=float(i), has_screener=i % 3 == 0) for i, t in enumerate(tickers)]

    store = MemoryStore()
    deps = Deps(load, analyze)
    earlier = run(now=mc.session_close(days[-3]) + timedelta(hours=1), store=store, price_conn=conn, deps=deps)
    if earlier.slate_id is not None:
        store.picks[("dry-run-player", earlier.slate_id)] = [Pick(t, "beat") for t in earlier.tickers]
    return store, conn, deps


def live_deps(conn, store: HostedStore, now: datetime) -> Deps:
    from universe_refresh import load_candidates

    edgar = hosted_market.make_edgar()
    src = hosted_market.Sources(candidates=load_candidates(), cik=edgar.cik if edgar else None)
    analyze = hosted_market.make_analyzer(conn, mc.last_completed_session(now), edgar, analyst.default_runner())
    return Deps(
        load_companies=lambda day: hosted_market.refresh_universe(conn, store, src, day, now),
        analyze=analyze,
        load_settlement_prices=lambda tickers, first, day: hosted_market.load_settlement_prices(
            conn, src.fetch_prices, tickers, first, day, now),
        now=clock.utcnow)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Run offline on synthetic data in memory.")
    parser.add_argument("--now", help="Timezone-aware ISO timestamp for --dry-run.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.dry_run:
        now = datetime.fromisoformat(args.now or DRY_RUN_NOW)
        if now.tzinfo is None:
            parser.error("--now needs a timezone offset")
        store, conn, deps = dry_run_world(now)
        result = run(now=now, store=store, price_conn=conn, deps=deps)
    else:
        if args.now:
            parser.error("--now is only for --dry-run")
        url = os.environ.get("DATABASE_URL", "").strip()
        if not url:
            log.error("DATABASE_URL is not set. Use --dry-run to run offline.")
            return 2
        live_ok = (
            (config.CLAUDE_RUNNER == "xai" and bool(config.XAI_API_KEY))
            or (config.CLAUDE_RUNNER == "api" and bool(config.ANTHROPIC_API_KEY))
        )
        if not live_ok:
            log.error(
                "Live runs need STOCK_DESK_CLAUDE_RUNNER=xai (or api) and the matching API key "
                "(XAI_API_KEY or ANTHROPIC_API_KEY)."
            )
            return 2
        if not config.SEC_USER_AGENT:
            log.error("Live runs need SEC_USER_AGENT to look up issuer IDs.")
            return 2
        now = clock.utcnow()
        pg = PostgresStore(url)
        conn = db.connect(":memory:")
        try:
            pg.apply_schema()
            result = run(now=now, store=pg, price_conn=conn, deps=live_deps(conn, pg, now))
        finally:
            conn.close()
            pg.close()

    print(json.dumps({**asdict(result), "dry_run": args.dry_run,
                      "data": "synthetic" if args.dry_run else "live",
                      "benchmark": BENCHMARK_LABEL, "disclaimer": DISCLAIMER}, indent=2))
    # A deferred settlement needs attention, but only after tonight's slate is out.
    return 1 if result.deferred else 0


if __name__ == "__main__":
    raise SystemExit(main())
