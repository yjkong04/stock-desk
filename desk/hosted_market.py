"""Market data for the hosted nightly job on a machine with no local `data/desk.db`.

Prices go into a scratch SQLite database through `desk.splits`, so `desk.hosted_game` and `desk.slate`
read them unchanged. Company profiles persist in the hosted store and are refreshed a slice per night.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from desk import analyst, config, db, hosted_analyst, signals, slate, splits
from desk import market_calendar as mc
from desk.fetch import bundle, company, news, prices, throttle
from desk.fetch.edgar import Edgar
from desk.hosted_analyst import HostedCardAnalysis
from desk.hosted_store import HostedStore, Profile

log = logging.getLogger(__name__)

HISTORY_DAYS = 120          # enough sessions for the 63-day momentum signal
SETTLEMENT_LEAD_DAYS = 10   # history before an entry day, so a split across it is recognized
CHUNK = 50
PROFILE_MAX_AGE = timedelta(days=7)
PROFILE_BUDGET = 150        # profile lookups per night (about one per second)
MAX_CONSECUTIVE_FAILURES = 10
NEWS_LOOKBACK_DAYS = 3
FILINGS_LOOKBACK_DAYS = 7


class MarketDataError(RuntimeError):
    """The provider returned nothing usable, so this run can't be trusted."""


@dataclass
class Sources:
    candidates: list[dict]
    fetch_prices: Callable = prices.fetch_prices
    overview: Callable = company.overview
    cik: Callable[[str], int] | None = None
    limiter: throttle.RateLimiter = field(
        default_factory=lambda: throttle.RateLimiter(config.UNIVERSE_YFINANCE_CALLS_PER_SECOND))


def load_prices(conn, fetch: Callable, tickers: list[str], start: date, day: date, now: datetime) -> list[str]:
    """Fetch and store prices through `day`. Returns the tickers that failed."""
    # Ask up to today so a split effective this morning is seen (see splits.store_prices).
    until = max(day, now.astimezone(ZoneInfo(config.MARKET_TZ)).date())
    failed: list[str] = []
    ordered = sorted(set(tickers))
    for i in range(0, len(ordered), CHUNK):
        chunk = ordered[i:i + CHUNK]
        rows, missing = fetch(chunk, start, until)
        for note in splits.store_prices(conn, rows, day):
            log.info("%s", note)
        failed += missing
        if len(chunk) == CHUNK and not rows:
            raise MarketDataError(f"No prices for any of {CHUNK} tickers; stopping instead of retrying each one.")
    if failed:
        log.warning("No prices for %d ticker(s): %s", len(failed), ", ".join(failed[:20]))
    return failed


def load_settlement_prices(conn, fetch: Callable, tickers: list[str], first: date, day: date,
                           now: datetime) -> None:
    load_prices(conn, fetch, [*tickers, config.BENCHMARK], first - timedelta(days=SETTLEMENT_LEAD_DAYS), day, now)


def refresh_profiles(store: HostedStore, src: Sources, now: datetime, seed: int,
                     budget: int = PROFILE_BUDGET) -> dict[str, Profile]:
    """Fill missing profiles, then refresh the oldest stale ones. A failed lookup keeps the cached profile."""
    cached = store.universe()
    names = {c["ticker"]: c["name"] for c in src.candidates}
    if src.cik is None:
        log.warning("SEC_USER_AGENT is not set, so issuer IDs can't be looked up; using cached profiles only.")
        return {t: p for t, p in cached.items() if t in names}
    missing = sorted(t for t in names if t not in cached)
    random.Random(seed).shuffle(missing)  # a partial first fill isn't just the start of the alphabet
    stale = sorted((t for t in names if t in cached and now - cached[t].updated_at > PROFILE_MAX_AGE),
                   key=lambda t: (cached[t].updated_at, t))
    fresh: list[Profile] = []
    failures = 0
    for t in (missing + stale)[:budget]:
        try:
            issuer = str(src.cik(t))
        except Exception as e:
            log.warning("No issuer ID for %s (%s)", t, type(e).__name__)
            failures += 1
            if failures >= MAX_CONSECUTIVE_FAILURES:
                log.warning("%d profile lookups failed in a row; stopping for tonight.", failures)
                break
            continue
        src.limiter.wait()
        info = src.overview(t)
        sector, cap = slate.known_sector(info.get("sector")), db.valid_market_cap(info.get("market_cap"))
        if sector is None or cap is None:
            failures += 1
            log.warning("Incomplete profile for %s; keeping any cached one.", t)
            if failures >= MAX_CONSECUTIVE_FAILURES:
                log.warning("%d profile lookups failed in a row; stopping for tonight.", failures)
                break
            continue
        failures = 0
        fresh.append(Profile(t, issuer, info.get("name") or names[t], sector, cap, now))
    store.upsert_universe(fresh)
    cached.update({p.ticker: p for p in fresh})
    log.info("Refreshed %d company profile(s).", len(fresh))
    return {t: p for t, p in cached.items() if t in names}


def screener_scores(conn, tickers: list[str], day: date) -> dict[str, float]:
    """Names with at least one `signals.anomaly_flags` alert, ranked by alert count then |z-score|."""
    out: dict[str, float] = {}
    for t in tickers:
        sig = signals.compute_for_ticker(conn, t, day)
        flags = signals.anomaly_flags(sig) if sig else []
        if sig and flags:
            out[t] = len(flags) + min(abs(sig.get("zscore_vs_own_history", 0.0)), 9.9) / 10
    return out


def refresh_universe(conn, store: HostedStore, src: Sources, day: date, now: datetime) -> list[slate.Company]:
    profiles = refresh_profiles(store, src, now, slate.selection_seed(day))
    for p in profiles.values():
        db.upsert_universe_company_profile(conn, p.ticker, sector=p.sector, issuer_id=p.issuer_id,
                                           market_cap=p.market_cap, now=p.updated_at, name=p.name)
    if not profiles:
        return []
    load_prices(conn, src.fetch_prices, [*profiles, config.BENCHMARK], day - timedelta(days=HISTORY_DAYS), day, now)
    if db.get_price(conn, config.BENCHMARK, day, "close") is None:
        raise MarketDataError(f"No S&P 500 close for {day.isoformat()}.")
    return slate.companies_from_db(conn, screener_scores=screener_scores(conn, sorted(profiles), day))


def make_edgar() -> Edgar | None:
    try:
        return Edgar(config.SEC_USER_AGENT)
    except Exception:
        return None


def make_analyzer(conn, day: date, edgar, runner: analyst.Runner,
                  gather: Callable = bundle.gather) -> Callable[[str], HostedCardAnalysis]:
    def news_fn(t: str, since: date, until: date) -> list[dict]:
        return news.company_news(t, since, until, config.FINNHUB_API_KEY)

    def analyze(ticker: str) -> HostedCardAnalysis:
        td = gather(ticker, day=day, filings_since=day - timedelta(days=FILINGS_LOOKBACK_DAYS),
                    news_since=day - timedelta(days=NEWS_LOOKBACK_DAYS),
                    recent_closes=db.recent_closes(conn, ticker, day, 30), edgar=edgar, news=news_fn)
        if td.missing:
            log.warning("%s is missing: %s", ticker, "; ".join(td.missing))
        data = dict(td.data)
        sig = signals.compute_for_ticker(conn, ticker, day)
        if sig:
            data["quant_signals"] = sig
            flags = signals.anomaly_flags(sig)
            if flags:
                data["signal_alerts"] = flags
        data["session_date"] = mc.next_trading_day(day).isoformat()
        return hosted_analyst.analyze_hosted_card(ticker, data, allowed_urls=set(td.urls), runner=runner)

    return analyze
