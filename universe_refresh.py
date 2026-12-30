"""Batch refresh of screening data for the universe candidate list (Phase 4, Sub-project A).

Two independent kinds, run separately because they have very different cost and natural update
frequency -- see docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md section
5:

  universe_refresh.py --kind price         (cheap, run daily)
  universe_refresh.py --kind fundamentals  (expensive, run weekly)

Each mirrors nightly.py's shape: a Deps dataclass for injected fetchers, a run()/_run() split so
the lock is always released, and one try/except per ticker so a single bad ticker never aborts
the whole run.
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from desk import clock, config, db, lock, signals, slate, splits, valuation
from desk.fetch import company, prices, throttle
from desk.fetch.edgar import Edgar, quarterly_only, trailing_year

CANDIDATES_PATH = config.DATA_DIR / "universe" / "sp500_constituents.csv"
PRICE_LOCK_PATH = config.DATA_DIR / "universe_price.lock"
FUNDAMENTALS_LOCK_PATH = config.DATA_DIR / "universe_fundamentals.lock"


def load_candidates(path: Path = CANDIDATES_PATH) -> list[dict]:
    """Load the screening universe. Share-class dots become dashes (BRK.B -> BRK-B) so Yahoo and
    SEC EDGAR lookups use the same spelling as the watchlist."""
    with open(path, newline="") as f:
        return [{"ticker": db.dashed_share_class(db.normalize_ticker(row["ticker"])), "name": row["name"]}
                for row in csv.DictReader(f)]


class FundamentalsSource(Protocol):
    """The parts of Edgar this job uses, so tests can pass a fake."""

    def history(self, ticker: str) -> dict[str, list[dict]]: ...
    def cik(self, ticker: str) -> int: ...


@dataclass
class Deps:
    fetch_prices: Callable = prices.fetch_prices
    edgar: FundamentalsSource | None = None  # None if SEC_USER_AGENT isn't set
    company_overview: Callable = company.overview
    edgar_limiter: throttle.RateLimiter = field(
        default_factory=lambda: throttle.RateLimiter(config.UNIVERSE_EDGAR_CALLS_PER_SECOND))
    yfinance_limiter: throttle.RateLimiter = field(
        default_factory=lambda: throttle.RateLimiter(config.UNIVERSE_YFINANCE_CALLS_PER_SECOND))


def default_deps() -> Deps:
    try:
        edgar = Edgar(config.SEC_USER_AGENT)
    except Exception:
        edgar = None
    return Deps(edgar=edgar)


def run_price(*, now, db_path, lock_path, deps: Deps) -> str:
    if not lock.acquire(lock_path, now):
        return "locked"
    try:
        return _run_price(now=now, db_path=db_path, deps=deps)
    finally:
        lock.release(lock_path)


def _run_price(*, now, db_path, deps: Deps) -> str:
    conn = db.connect(db_path)
    try:
        candidates = load_candidates(CANDIDATES_PATH)
        db.upsert_universe_candidates(conn, candidates, now)
        db.merge_dotted_universe_candidates(conn)
        tickers = db.universe_candidate_tickers(conn)
        run_id = db.create_universe_run(conn, "price", now)
        day = now.date()

        by_start: dict = {}
        for t in tickers:
            by_start.setdefault(splits.fetch_start(conn, t, day), []).append(t)
        rows_all, failed_fetch = [], []
        for start, ts in by_start.items():
            r, f = deps.fetch_prices(ts, start, day)
            rows_all += r
            failed_fetch += f
        # The paper ledger shares this table, so prices must be stored as traded here too.
        notes = splits.store_prices(conn, rows_all, day)

        ok = 0
        metric_rows = []
        retrieved = clock.iso(now)
        for t in tickers:
            if t in failed_fetch:
                db.record_universe_ticker(conn, run_id, t, "failed", "no price data")
                continue
            try:
                sig = signals.compute_for_ticker(conn, t, day)
                if not sig:
                    db.record_universe_ticker(conn, run_id, t, "failed", "not enough price history yet")
                    continue
                for key, value in sig.items():
                    metric_rows.append({"ticker": t, "metric_key": key, "value": value,
                                        "category": "quantitative_risk", "as_of": day.isoformat(),
                                        "source": "yfinance", "retrieved_at": retrieved})
                db.record_universe_ticker(conn, run_id, t, "ok")
                ok += 1
            except Exception as e:
                db.record_universe_ticker(conn, run_id, t, "failed", f"{type(e).__name__}: {str(e)[:200]}")
        db.upsert_universe_metrics(conn, metric_rows)

        status = "ok" if ok == len(tickers) else ("failed" if ok == 0 else "partial")
        if not tickers:
            status = "failed"
        db.finish_universe_run(conn, run_id, status, "; ".join(notes) or None, clock.utcnow())
        return status
    finally:
        conn.close()


def run_fundamentals(*, now, db_path, lock_path, deps: Deps) -> str:
    if not lock.acquire(lock_path, now):
        return "locked"
    try:
        return _run_fundamentals(now=now, db_path=db_path, deps=deps)
    finally:
        lock.release(lock_path)


def _run_fundamentals(*, now, db_path, deps: Deps) -> str:
    conn = db.connect(db_path)
    try:
        candidates = load_candidates(CANDIDATES_PATH)
        db.upsert_universe_candidates(conn, candidates, now)
        db.merge_dotted_universe_candidates(conn)
        tickers = db.universe_candidate_tickers(conn)
        run_id = db.create_universe_run(conn, "fundamentals", now)
        if deps.edgar is None:
            db.finish_universe_run(conn, run_id, "failed", "SEC client unavailable: check SEC_USER_AGENT in .env",
                                   clock.utcnow())
            return "failed"

        ok = 0
        metric_rows = []
        refreshed = []
        retrieved = clock.iso(now)
        for t in tickers:
            try:
                deps.edgar_limiter.wait()
                history = valuation.recent(throttle.call_with_backoff(
                    deps.edgar.history, t, retryable=(ConnectionError, TimeoutError)), now.date())
                deps.yfinance_limiter.wait()
                overview = throttle.call_with_backoff(deps.company_overview, t)
                market_cap = overview.get("market_cap")
                # Hosted-game slate selection needs sector + issuer CIK without live lookups at
                # selection time. A value this fetch lacks keeps its cached one, or stays None.
                try:
                    issuer_id = str(deps.edgar.cik(t))
                except Exception:
                    issuer_id = None
                profile_cap = None
                if market_cap is not None and math.isfinite(market_cap) and market_cap > 0:
                    profile_cap = float(market_cap)
                kept = db.upsert_universe_company_profile(
                    conn, t, sector=slate.known_sector(overview.get("sector")), issuer_id=issuer_id,
                    market_cap=profile_cap, now=now,
                    name=overview.get("name"),
                )
                ratios = valuation.compute_ratios({key: periods[-1] for key, periods in history.items()},
                                                  trailing_year(history), market_cap, today=now.date())
                # Growth rates must compare like periods: a quarter against the same quarter a year
                # earlier, never a quarter against a mixed-in full-fiscal-year total. quarterly_only()
                # restricts each metric to a single cadence first (see edgar.quarterly_only's docstring).
                # The Screening page's revenue_yoy_growth filter reads these rows.
                growth = valuation.compute_growth_rates(valuation.recent(quarterly_only(history), now.date()))
                for key, metric in {**growth, **ratios}.items():
                    metric_rows.append({"ticker": t, "metric_key": key, "value": metric["value"],
                                        "category": metric["category"], "as_of": metric["as_of"],
                                        "source": "edgar", "retrieved_at": retrieved})
                if market_cap is not None:
                    metric_rows.append({"ticker": t, "metric_key": "market_cap", "value": market_cap,
                                        "category": "market_cap", "as_of": None,
                                        "source": "yfinance", "retrieved_at": retrieved})
                # EDGAR succeeding is enough to call this ticker "ok" -- market_cap is a separate,
                # independently-failing source (yfinance's unreliable .info scraping; see
                # docs/data_sources.md). But "ok" must not silently mean "everything succeeded":
                # a missing market_cap also means price_to_sales was never computable (it needs
                # both), so note it on the run record rather than letting a status check alone
                # imply full coverage.
                note = None if market_cap is not None else "market_cap unavailable (yfinance) -- price_to_sales not computed"
                if kept:
                    note = "; ".join(filter(None, [note, f"kept cached {', '.join(kept)}"]))
                db.record_universe_ticker(conn, run_id, t, "ok", note)
                ok += 1
                refreshed.append(t)
            except Exception as e:
                db.record_universe_ticker(conn, run_id, t, "failed", f"{type(e).__name__}: {str(e)[:200]}")
        # A ratio that can no longer be computed must disappear, not keep last week's value.
        db.delete_universe_metrics(conn, refreshed, source="edgar")
        db.upsert_universe_metrics(conn, metric_rows)

        status = "ok" if ok == len(tickers) else ("failed" if ok == 0 else "partial")
        if not tickers:
            status = "failed"
        db.finish_universe_run(conn, run_id, status, None, clock.utcnow())
        return status
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=["price", "fundamentals"], required=True)
    args = parser.parse_args()
    now = clock.utcnow()
    if args.kind == "price":
        status = run_price(now=now, db_path=config.DB_PATH, lock_path=PRICE_LOCK_PATH, deps=default_deps())
    else:
        status = run_fundamentals(now=now, db_path=config.DB_PATH, lock_path=FUNDAMENTALS_LOCK_PATH,
                                  deps=default_deps())
    print(f"{clock.iso(now)} universe_refresh --kind {args.kind}: {status}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
