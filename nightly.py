"""Nightly job, run by launchd at 12:00am (nightly) and 10:00am (retry if needed).

fetch prices → record fills → expire → mark to market → scorecard → macro → analyze each ticker → digest.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from desk import analyst, clock, config, db, lock, portfolio, power, scorecard, signals, snapshot, splits
from desk import market_calendar as mc
from desk import notify as notify_mod
from desk.fetch import bundle, macro, news, prices
from desk.fetch.edgar import Edgar
from desk.rules import apply_rules


@dataclass
class Deps:
    fetch_prices: Callable = prices.fetch_prices
    gather: Callable | None = None       # (ticker, day, filings_since, news_since, recent_closes) -> TickerData
    fetch_macro: Callable | None = None  # () -> (rows, failed)
    analyze: Callable = analyst.analyze_ticker
    digest: Callable = analyst.write_digest
    notify: Callable = field(default=notify_mod.notify)


def default_deps() -> Deps:
    try:
        edgar = Edgar(config.SEC_USER_AGENT)
    except Exception:
        edgar = None

    def news_fn(ticker, since, until):
        return news.company_news(ticker, since, until, config.FINNHUB_API_KEY)

    def gather(ticker, day, filings_since, news_since, closes):
        return bundle.gather(ticker, day=day, filings_since=filings_since, news_since=news_since,
                             recent_closes=closes, edgar=edgar, news=news_fn)

    return Deps(gather=gather, fetch_macro=lambda: macro.fred_latest(list(config.FRED_SERIES), config.FRED_API_KEY))


def run(*, now: datetime, db_path: Path, raw_dir: Path, lock_path: Path, deps: Deps) -> str:
    if not lock.acquire(lock_path, now):
        return "locked"
    try:
        return _run(now=now, db_path=db_path, raw_dir=raw_dir, deps=deps)
    finally:
        lock.release(lock_path)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _run(*, now: datetime, db_path: Path, raw_dir: Path, deps: Deps) -> str:
    conn = db.connect(db_path)
    try:
        day = mc.last_completed_session(now)
        watch = db.active_watchlist(conn)
        prior = db.runs_for(conn, day)
        done = db.tickers_done(conn, day)
        todo = [t for t in watch if t not in done]
        if prior and not todo:
            return "up-to-date"
        kind = "retry" if prior else "nightly"
        run_id = db.create_run(conn, day, kind, now)
        started = clock.utcnow()

        def current_time() -> datetime:
            # `now` advanced by the time this run has taken so far (main() passes the real clock as `now`).
            return now + (clock.utcnow() - started)

        try:
            notes: list[str] = []

            # 1. Prices: long history for new tickers; for the rest, from the day after the last stored price
            #    (so a gap gets backfilled), with at least a 10-day overlap. Tickers never checked for splits
            #    (all of them, the first time an older database gets here) are fetched again from their first
            #    stored day, so that every stored price ends up as traded (see desk/splits.py).
            past_calls = set(db.proposal_tickers_never_split_checked(conn))
            current = sorted(set(watch) | set(portfolio.positions(conn)) | {config.BENCHMARK}
                              | set(db.tickers_needing_outcomes(conn)))
            universe = sorted(set(current) | past_calls)
            # Ask up to today: a split effective this morning has already changed the prices of `day`.
            until = max(day, now.astimezone(ZoneInfo(config.MARKET_TZ)).date())
            by_start: dict = {}
            for t in universe:
                last = db.last_price_date(conn, t)
                start = (day - timedelta(days=config.PRICE_HISTORY_DAYS) if last is None
                         else min(last + timedelta(days=1), day - timedelta(days=10)))
                if last is not None:
                    checked = db.split_checked_through(conn, t)
                    start = min(start, db.first_price_date(conn, t) if checked is None
                                else checked - timedelta(days=10))
                by_start.setdefault(start, []).append(t)
            rows, failed = [], []
            for start in sorted(by_start):
                r, f = deps.fetch_prices(by_start[start], start, until)
                rows += r
                failed += f
            notes += splits.store_prices(conn, rows, day)
            snapshot.save(raw_dir, day, "prices", rows)
            # A past call's ticker that can't be fetched any more (delisted, say) isn't worth a nightly warning.
            missing = [t for t in failed if t in current]
            if missing:
                notes.append(f"No prices for: {', '.join(missing)}")
            no_price_today = set(failed) | {t for t in universe if db.get_price(conn, t, day, "close") is None}

            def mark() -> None:
                unpriced = portfolio.unpriced_for_marking(conn, day)
                if unpriced:
                    notes.append(f"Mark-to-market skipped: no prices for {', '.join(unpriced)} on {day.isoformat()}.")
                else:
                    portfolio.mark_to_market(conn, day)

            def correct_for_splits() -> None:
                n_days = portfolio.correct_equity_for_splits(conn)
                n_calls = scorecard.correct_outcomes_for_splits(conn)
                if n_days or n_calls:
                    notes.append(f"Recalculated for stock splits: {_plural(n_days, 'daily value')}, "
                                 f"{_plural(n_calls, 'call score')}")

            # 2. Ledger upkeep. Each step is independent; one failing doesn't stop the others.
            for label, step in (
                ("Fills", lambda: portfolio.fill_approved(conn, day)),
                ("Expiry", lambda: portfolio.expire_pending(conn, day)),
                ("Split corrections", correct_for_splits),
                ("Mark-to-market", mark),
                ("Scorecard", lambda: scorecard.update_outcomes(conn, day)),
            ):
                try:
                    step()
                except Exception as e:
                    notes.append(f"{label} skipped ({type(e).__name__}: {str(e)[:120]})")

            # 3. Macro context.
            try:
                mrows, mfailed = deps.fetch_macro()
                db.upsert_macro(conn, mrows)
                snapshot.save(raw_dir, day, "macro", mrows)
                if mfailed:
                    notes.append(f"Macro data missing: {', '.join(mfailed)}")
            except Exception as e:
                notes.append(f"Macro data skipped ({type(e).__name__})")

            # 4. One analysis per ticker.
            last_ok = db.last_ok_date(conn, before=day)
            default_since = last_ok + timedelta(days=1) if last_ok else day - timedelta(days=7)
            next_open = mc.session_open(mc.next_trading_day(day))
            ok = 0
            for t in todo:
                try:
                    since = default_since if db.recent_summaries(conn, t, 1) else day - timedelta(days=7)
                    td = deps.gather(t, day, since, since, db.recent_closes(conn, t, day, 30))
                    if t in no_price_today:
                        td.missing.append(f"prices (no data for {day.isoformat()})")
                    sig = signals.compute_for_ticker(conn, t, day)
                    if sig:
                        td.data["quant_signals"] = sig
                        flags = signals.anomaly_flags(sig)
                        if flags:
                            td.data["signal_alerts"] = flags
                    else:
                        td.missing.append("quant signals (not enough price history yet)")
                    snapshot.save(raw_dir, day, f"ticker_{t}", {"data": td.data, "missing": td.missing})
                    state = portfolio.state_at(conn, portfolio.held_prices(conn, day), day)
                    pv = state.portfolio_value
                    port = {"cash_pct": round(state.cash / pv, 4) if pv else 0.0,
                            "position_pct": round(state.holdings_value.get(t, 0.0) / pv, 4) if pv else 0.0,
                            "max_position_pct": config.MAX_POSITION_PCT, "long_only": True,
                            "citable_sources": len(td.urls)}
                    past = db.recent_summaries(conn, t, config.SUMMARY_HISTORY)
                    try:
                        a = deps.analyze(t, td.data, port, past, td.missing)
                    except analyst.NoEvidenceError as e:
                        # A trade with nothing cited is never a proposal, but the night's review still counts.
                        if e.analysis is not None:
                            db.save_summary(conn, run_id, t, day, e.analysis.model_dump_json())
                        db.record_ticker(conn, run_id, t, "ok", "Proposal dropped: no cited evidence.")
                        ok += 1
                        continue
                    db.save_summary(conn, run_id, t, day, a.model_dump_json())
                    note = None
                    if a.action != "hold":
                        bad = analyst.unverified_sources(a, td.urls)
                        if bad:
                            note = f"Proposal rejected: it cited {_plural(len(bad), 'source')} that weren't fetched."
                        else:
                            rr = apply_rules(a.action, t, a.size_pct, state)
                            if rr.size_pct > 0:
                                at = current_time()
                                portfolio.create_proposal(conn, run_id=run_id, ticker=t, as_of_date=day, analysis=a,
                                                          size_pct=rr.size_pct, rule_note=rr.note,
                                                          incomplete_data=bool(td.missing), late=at >= next_open,
                                                          now=at)
                            else:
                                note = f"Proposal dropped by the rules: {rr.note}"
                    db.record_ticker(conn, run_id, t, "ok", note)
                    ok += 1
                except Exception as e:
                    db.record_ticker(conn, run_id, t, "failed", f"{type(e).__name__}: {str(e)[:200]}")

            # 5. Morning Brief digest.
            summaries = db.summaries_for_day(conn, day)
            if ok and summaries:
                try:
                    db.save_digest(conn, run_id, day, deps.digest(summaries, db.latest_macro(conn)))
                except Exception as e:
                    notes.append(f"Digest skipped ({type(e).__name__})")

            failed_n = len(todo) - ok
            status = "ok" if failed_n == 0 else ("failed" if ok == 0 else "partial")
            if not watch:
                notes.append("The watchlist is empty.")
            db.finish_run(conn, run_id, status, "; ".join(notes) or None, clock.utcnow())

            pending = db.count_pending(conn)
            waiting = f"{_plural(pending, 'proposal')} waiting for you."
            deps.notify({
                "ok": waiting,
                "partial": f"Partial run: {_plural(failed_n, 'ticker')} failed. {waiting}",
                "failed": ("Run failed: no tickers were analyzed. A retry runs at 10am." if kind == "nightly"
                           else "Run failed: no tickers were analyzed. Check the Run log."),
            }[status])
            return status
        except Exception as e:
            try:
                db.finish_run(conn, run_id, "failed", f"Run crashed ({type(e).__name__})", clock.utcnow())
            finally:
                deps.notify("Run failed: the nightly job crashed. Check data/logs/nightly.err.log.")
            return "failed"
    finally:
        conn.close()


def main() -> int:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    power.keep_awake()
    power.wait_for_network()
    status = run(now=clock.utcnow(), db_path=config.DB_PATH, raw_dir=config.RAW_DIR,
                 lock_path=config.LOCK_PATH, deps=default_deps())
    print(f"{clock.iso(clock.utcnow())} nightly: {status}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
