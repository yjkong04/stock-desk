"""SQLite schema and every query the app needs."""
from __future__ import annotations

import json
import math
import numbers
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import overload

from desk import clock, config

SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
  ticker TEXT PRIMARY KEY, added_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, as_of_date TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('nightly','retry')),
  started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running','ok','partial','failed','skipped')),
  notes TEXT);
CREATE TABLE IF NOT EXISTS run_tickers (
  run_id INTEGER NOT NULL REFERENCES runs(id), ticker TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ok','failed')), error TEXT,
  PRIMARY KEY (run_id, ticker));
CREATE TABLE IF NOT EXISTS summaries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
  ticker TEXT NOT NULL, as_of_date TEXT NOT NULL, summary_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
  ticker TEXT NOT NULL, as_of_date TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('buy','sell')), size_pct REAL NOT NULL,
  thesis TEXT NOT NULL, evidence_json TEXT NOT NULL, risks_json TEXT NOT NULL,
  confidence TEXT NOT NULL CHECK (confidence IN ('low','medium','high')),
  invalidation TEXT NOT NULL, rule_adjustment TEXT,
  incomplete_data INTEGER NOT NULL DEFAULT 0, late INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','approved','rejected','expired','filled','unfillable')),
  decided_at TEXT, decision_note TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fills (
  id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER NOT NULL REFERENCES proposals(id),
  ticker TEXT NOT NULL, side TEXT NOT NULL CHECK (side IN ('buy','sell')),
  shares REAL NOT NULL, price REAL NOT NULL, filled_on TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prices (
  ticker TEXT NOT NULL, date TEXT NOT NULL, open REAL NOT NULL, close REAL NOT NULL,
  adj_close REAL, source TEXT NOT NULL, PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS splits (
  ticker TEXT NOT NULL, ex_date TEXT NOT NULL, ratio REAL NOT NULL CHECK (ratio > 0),
  source TEXT NOT NULL, PRIMARY KEY (ticker, ex_date));
CREATE TABLE IF NOT EXISTS split_checks (
  ticker TEXT PRIMARY KEY, checked_through TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS equity (
  date TEXT PRIMARY KEY, portfolio_value REAL NOT NULL, cash REAL NOT NULL, spy_value REAL NOT NULL);
CREATE TABLE IF NOT EXISTS outcomes (
  proposal_id INTEGER NOT NULL REFERENCES proposals(id),
  horizon TEXT NOT NULL CHECK (horizon IN ('1w','1m','3m')),
  ticker_return REAL NOT NULL, spy_return REAL NOT NULL, measured_on TEXT NOT NULL,
  PRIMARY KEY (proposal_id, horizon));
CREATE TABLE IF NOT EXISTS macro (
  series_id TEXT NOT NULL, date TEXT NOT NULL, value REAL NOT NULL, PRIMARY KEY (series_id, date));
CREATE TABLE IF NOT EXISTS digests (
  run_id INTEGER PRIMARY KEY REFERENCES runs(id), as_of_date TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_notes (
  ticker TEXT PRIMARY KEY, notes TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS universe_candidates (
  ticker TEXT PRIMARY KEY, name TEXT NOT NULL, added_at TEXT NOT NULL,
  sector TEXT, issuer_id TEXT, market_cap REAL, profile_updated_at TEXT);
CREATE TABLE IF NOT EXISTS universe_metrics (
  ticker TEXT NOT NULL, metric_key TEXT NOT NULL, value REAL NOT NULL,
  category TEXT NOT NULL, as_of TEXT, source TEXT NOT NULL, retrieved_at TEXT NOT NULL,
  PRIMARY KEY (ticker, metric_key));
CREATE TABLE IF NOT EXISTS universe_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('price','fundamentals')),
  started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running','ok','partial','failed')),
  notes TEXT);
CREATE TABLE IF NOT EXISTS universe_run_tickers (
  run_id INTEGER NOT NULL REFERENCES universe_runs(id), ticker TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ok','failed')), error TEXT,
  PRIMARY KEY (run_id, ticker));
"""

TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_PRICE_FIELDS = {"open", "close", "adj_close"}


def connect(path, check_same_thread: bool = True) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a table already existed. CREATE TABLE IF NOT EXISTS (in SCHEMA)
    only helps brand-new databases; existing ones need an explicit ALTER TABLE."""
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(prices)")}
    if "adj_close" not in cols:
        conn.execute("ALTER TABLE prices ADD COLUMN adj_close REAL")
        conn.commit()
    ucols = {row["name"] for row in conn.execute("PRAGMA table_info(universe_candidates)")}
    for name, decl in (
        ("sector", "TEXT"),
        ("issuer_id", "TEXT"),
        ("market_cap", "REAL"),
        ("profile_updated_at", "TEXT"),
    ):
        if name not in ucols:
            conn.execute(f"ALTER TABLE universe_candidates ADD COLUMN {name} {decl}")
    conn.commit()

# --- settings -------------------------------------------------------------
# With a string default the result is never None; the overloads let the type checker know that.
@overload
def get_setting(conn, key: str, default: str) -> str: ...
@overload
def get_setting(conn, key: str, default: None = None) -> str | None: ...
def get_setting(conn, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return default if row is None else row["value"]


def set_setting(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    conn.commit()


# --- research notes --------------------------------------------------------
def get_research_notes(conn, ticker: str) -> str:
    row = conn.execute("SELECT notes FROM research_notes WHERE ticker=?",
                       (ticker.strip().upper(),)).fetchone()
    return "" if row is None else row["notes"]


def save_research_notes(conn, ticker: str, notes: str, now: datetime, replacing: str) -> bool:
    """Saves only if the stored notes still read `replacing` ("" if there were none), the text the writer
    started from. Returns False, changing nothing, if another window has saved something else since."""
    saved = conn.execute(
        "INSERT INTO research_notes (ticker, notes, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(ticker) DO UPDATE SET notes=excluded.notes, updated_at=excluded.updated_at "
        "WHERE research_notes.notes = ?",
        (ticker.strip().upper(), notes, clock.iso(now), replacing),
    ).rowcount > 0
    conn.commit()
    return saved


# --- watchlist ------------------------------------------------------------
def normalize_ticker(ticker: str) -> str:
    t = ticker.strip().upper()
    if not TICKER_RE.match(t):
        raise ValueError(f"{ticker.strip()!r} doesn't look like a ticker.")
    return t


def dashed_share_class(ticker: str) -> str:
    """BRK.B -> BRK-B, the spelling Yahoo and the SEC use. Other endings are left alone: ".L" or ".TO" is a foreign
    exchange, not a share class. Only for following a stock: data stored under a dotted ticker keeps its name."""
    return re.sub(r"\.([ABC])$", r"-\1", ticker)


# Older call sites and tests may still use the private name.
_dashed_share_class = dashed_share_class


def active_watchlist(conn) -> list[str]:
    return [r["ticker"] for r in conn.execute(
        "SELECT ticker FROM watchlist WHERE active=1 ORDER BY added_at, ticker")]


def add_ticker(conn, ticker: str, now: datetime, max_active: int = config.MAX_WATCHLIST) -> str:
    t = dashed_share_class(normalize_ticker(ticker))
    active = active_watchlist(conn)
    if t in {dashed_share_class(a) for a in active}:  # also matches an older BRK.B
        return t
    if len(active) >= max_active:
        raise ValueError(f"The watchlist is full ({max_active} tickers). Remove one first.")
    conn.execute("INSERT INTO watchlist (ticker, added_at, active) VALUES (?, ?, 1) "
                 "ON CONFLICT(ticker) DO UPDATE SET active=1", (t, clock.iso(now)))
    conn.commit()
    return t


def remove_ticker(conn, ticker: str) -> None:
    conn.execute("UPDATE watchlist SET active=0 WHERE ticker=?", (ticker.strip().upper(),))
    conn.commit()


# --- prices ---------------------------------------------------------------
def upsert_prices(conn, rows: list[dict]) -> None:
    """`adj_close` is optional per row (callers that only care about trading prices, like the paper-trading
    fetch path and most tests, can omit it entirely; it defaults to NULL)."""
    rows = [{"adj_close": None, **r} for r in rows]
    conn.executemany(
        "INSERT INTO prices (ticker, date, open, close, adj_close, source) "
        "VALUES (:ticker, :date, :open, :close, :adj_close, :source) "
        "ON CONFLICT(ticker, date) DO UPDATE SET open=excluded.open, close=excluded.close, "
        "adj_close=excluded.adj_close, source=excluded.source",
        rows,
    )
    conn.commit()


def get_price(conn, ticker: str, day: date, field: str) -> float | None:
    if field not in _PRICE_FIELDS:
        raise ValueError(f"unknown price field {field!r}")
    row = conn.execute(f"SELECT {field} FROM prices WHERE ticker=? AND date=?",
                       (ticker, day.isoformat())).fetchone()
    return None if row is None or row[0] is None else float(row[0])


def latest_close_on_or_before(conn, ticker: str, day: date) -> float | None:
    """The last close, per share as shares exist on `day` (an older close is restated for later splits)."""
    row = conn.execute("SELECT date, close FROM prices WHERE ticker=? AND date<=? ORDER BY date DESC LIMIT 1",
                       (ticker, day.isoformat())).fetchone()
    if row is None:
        return None
    return float(row["close"]) / split_factor(splits_for(conn, ticker), row["date"], day.isoformat())


def first_price_date(conn, ticker: str) -> date | None:
    row = conn.execute("SELECT MIN(date) FROM prices WHERE ticker=?", (ticker,)).fetchone()
    return None if row[0] is None else date.fromisoformat(row[0])


def last_price_date(conn, ticker: str) -> date | None:
    row = conn.execute("SELECT MAX(date) FROM prices WHERE ticker=?", (ticker,)).fetchone()
    return None if row[0] is None else date.fromisoformat(row[0])


def recent_closes(conn, ticker: str, day: date, n: int) -> list[dict]:
    """The last n closes, all per share as shares exist on `day`, so a split doesn't look like a crash."""
    splits = splits_for(conn, ticker)
    rows = conn.execute("SELECT date, close FROM prices WHERE ticker=? AND date<=? ORDER BY date DESC LIMIT ?",
                        (ticker, day.isoformat(), n)).fetchall()
    return [{"date": r["date"], "close": float(r["close"]) / split_factor(splits, r["date"], day.isoformat())}
            for r in reversed(rows)]


# --- splits ---------------------------------------------------------------
def splits_for(conn, ticker: str) -> dict[str, float]:
    """Ex-date (ISO) -> new shares per old share: 10.0 for a 10-for-1 split, 0.05 for a 1-for-20 reverse split."""
    rows = conn.execute("SELECT ex_date, ratio FROM splits WHERE ticker=? ORDER BY ex_date", (ticker,))
    return {r["ex_date"]: r["ratio"] for r in rows}


def split_factor(splits: dict[str, float], after: str, through: str) -> float:
    """How many shares one share held at the end of `after` has become by `through` (ISO dates).

    A split takes effect before the open on its ex-date, so prices and fills on that date are
    already in new shares."""
    return math.prod(ratio for ex_date, ratio in splits.items() if after < ex_date <= through)


def save_split(conn, ticker: str, ex_date: str, ratio: float, source: str) -> None:
    """Doesn't commit: the caller saves the split together with the prices it explains."""
    conn.execute("INSERT INTO splits (ticker, ex_date, ratio, source) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT(ticker, ex_date) DO UPDATE SET ratio=excluded.ratio, source=excluded.source",
                 (ticker, ex_date, ratio, source))


def delete_split(conn, ticker: str, ex_date: str) -> None:
    """Doesn't commit either."""
    conn.execute("DELETE FROM splits WHERE ticker=? AND ex_date=?", (ticker, ex_date))


def split_checked_through(conn, ticker: str) -> date | None:
    """Prices up to this day are known to be stored as traded. None: never checked (e.g. an older database)."""
    row = conn.execute("SELECT checked_through FROM split_checks WHERE ticker=?", (ticker,)).fetchone()
    return None if row is None else date.fromisoformat(row[0])


def set_split_checked(conn, ticker: str, day: date) -> None:
    """Doesn't commit, for the same reason as save_split."""
    conn.execute("INSERT INTO split_checks (ticker, checked_through) VALUES (?, ?) "
                 "ON CONFLICT(ticker) DO UPDATE SET checked_through=excluded.checked_through",
                 (ticker, day.isoformat()))


def clear_split_checked(conn, ticker: str) -> None:
    """Makes the next run fetch this ticker's whole stored history again. Doesn't commit either."""
    conn.execute("DELETE FROM split_checks WHERE ticker=?", (ticker,))


def proposal_tickers_never_split_checked(conn) -> list[str]:
    return [r["ticker"] for r in conn.execute(
        "SELECT DISTINCT ticker FROM proposals WHERE ticker NOT IN (SELECT ticker FROM split_checks)")]


# --- runs -----------------------------------------------------------------
def create_run(conn, as_of_date: date, kind: str, now: datetime) -> int:
    cur = conn.execute("INSERT INTO runs (as_of_date, kind, started_at) VALUES (?, ?, ?)",
                       (as_of_date.isoformat(), kind, clock.iso(now)))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, status: str, notes: str | None, now: datetime) -> None:
    conn.execute("UPDATE runs SET status=?, notes=?, finished_at=? WHERE id=?",
                 (status, notes, clock.iso(now), run_id))
    conn.commit()


def record_ticker(conn, run_id: int, ticker: str, status: str, error: str | None = None) -> None:
    conn.execute("INSERT OR REPLACE INTO run_tickers (run_id, ticker, status, error) VALUES (?, ?, ?, ?)",
                 (run_id, ticker, status, error))
    conn.commit()


def runs_for(conn, as_of_date: date) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM runs WHERE as_of_date=? ORDER BY id", (as_of_date.isoformat(),)).fetchall()


def tickers_done(conn, as_of_date: date) -> set[str]:
    rows = conn.execute("SELECT rt.ticker FROM run_tickers rt JOIN runs r ON r.id = rt.run_id "
                        "WHERE r.as_of_date=? AND rt.status='ok'", (as_of_date.isoformat(),))
    return {r["ticker"] for r in rows}


def tickers_needing_outcomes(conn) -> list[str]:
    """Tickers with proposals that still lack a 3-month outcome (kept priced even if off the watchlist)."""
    rows = conn.execute("SELECT DISTINCT ticker FROM proposals WHERE id NOT IN "
                        "(SELECT proposal_id FROM outcomes WHERE horizon='3m')")
    return [r["ticker"] for r in rows]


def latest_run(conn) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()


def last_ok_date(conn, before: date) -> date | None:
    row = conn.execute("SELECT MAX(as_of_date) FROM runs WHERE status IN ('ok','partial') AND as_of_date < ?",
                       (before.isoformat(),)).fetchone()
    return None if row[0] is None else date.fromisoformat(row[0])


def last_ok_date_for_ticker(conn, ticker: str, before: date) -> date | None:
    """The latest session this specific ticker was recorded ok, before `before` (None if never)."""
    row = conn.execute(
        "SELECT MAX(r.as_of_date) FROM run_tickers rt JOIN runs r ON r.id = rt.run_id "
        "WHERE rt.ticker=? AND rt.status='ok' AND r.as_of_date < ?",
        (ticker, before.isoformat())).fetchone()
    return None if row[0] is None else date.fromisoformat(row[0])


def failed_count(conn, run_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM run_tickers WHERE run_id=? AND status='failed'",
                        (run_id,)).fetchone()[0]


# --- summaries, digests ---------------------------------------------------
def save_summary(conn, run_id: int, ticker: str, as_of_date: date, summary_json: str) -> None:
    conn.execute("INSERT INTO summaries (run_id, ticker, as_of_date, summary_json) VALUES (?, ?, ?, ?)",
                 (run_id, ticker, as_of_date.isoformat(), summary_json))
    conn.commit()


def recent_summaries(conn, ticker: str, n: int) -> list[str]:
    rows = conn.execute("SELECT summary_json FROM summaries WHERE ticker=? ORDER BY as_of_date DESC, id DESC LIMIT ?",
                        (ticker, n)).fetchall()
    return [json.loads(r["summary_json"])["summary"] for r in reversed(rows)]


def summaries_for_day(conn, as_of_date: date) -> dict[str, str]:
    rows = conn.execute("SELECT ticker, summary_json FROM summaries WHERE as_of_date=? ORDER BY id",
                        (as_of_date.isoformat(),)).fetchall()
    return {r["ticker"]: json.loads(r["summary_json"])["summary"] for r in rows}


def save_digest(conn, run_id: int, as_of_date: date, text: str) -> None:
    conn.execute("INSERT OR REPLACE INTO digests (run_id, as_of_date, text) VALUES (?, ?, ?)",
                 (run_id, as_of_date.isoformat(), text))
    conn.commit()


def latest_digest(conn) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM digests ORDER BY as_of_date DESC, run_id DESC LIMIT 1").fetchone()


def count_pending(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM proposals WHERE status='pending'").fetchone()[0]


# --- macro ----------------------------------------------------------------
def upsert_macro(conn, rows: list[dict]) -> None:
    conn.executemany("INSERT OR REPLACE INTO macro (series_id, date, value) VALUES (:series_id, :date, :value)", rows)
    conn.commit()


def latest_macro(conn) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for (sid,) in conn.execute("SELECT DISTINCT series_id FROM macro").fetchall():
        rows = conn.execute("SELECT date, value FROM macro WHERE series_id=? ORDER BY date DESC LIMIT 2",
                            (sid,)).fetchall()
        out[sid] = {"date": rows[0]["date"], "value": rows[0]["value"],
                    "previous": rows[1]["value"] if len(rows) > 1 else None}
    return out


# --- universe (screening candidates and cached metrics) -------------------
def upsert_universe_candidates(conn, rows: list[dict], now: datetime) -> None:
    """Each row is {"ticker", "name"}. `added_at` is set only the first time a ticker appears;
    re-upserting an already-known ticker updates its name (in case it changed) but leaves
    added_at untouched, so it keeps meaning "first seen," not "last refreshed."."""
    for r in rows:
        conn.execute(
            "INSERT INTO universe_candidates (ticker, name, added_at) VALUES (?, ?, ?) "
            "ON CONFLICT(ticker) DO UPDATE SET name=excluded.name",
            (r["ticker"], r["name"], clock.iso(now)),
        )
    conn.commit()


def valid_market_cap(value) -> float | None:
    """The market cap as a float, or None unless it is a finite number above zero."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    cap = float(value)
    return cap if math.isfinite(cap) and cap > 0 else None


def upsert_universe_company_profile(
    conn,
    ticker: str,
    *,
    sector: str | None,
    issuer_id: str | None,
    market_cap: float | None,
    now: datetime,
    name: str | None = None,
) -> list[str]:
    """Cache sector / issuer CIK / market cap for slate selection. Never invents missing values.

    Callers (universe refresh, hosted-game prep) supply overview + EDGAR CIK; unit tests seed
    these fields directly so selection never needs a live network call.

    A None leaves the cached value in place, so one failed fetch doesn't empty the cache. Returns the
    fields kept that way. While any is kept, `profile_updated_at` stays at its earlier time.
    An invalid market cap counts as None, whether it is new or cached.
    """
    market_cap = valid_market_cap(market_cap)
    t = dashed_share_class(normalize_ticker(ticker))
    row = conn.execute("SELECT sector, issuer_id, market_cap, profile_updated_at "
                       "FROM universe_candidates WHERE ticker=?", (t,)).fetchone()
    kept: list[str] = []
    if row is None:
        if not name:
            raise ValueError(f"{t} is not in the universe candidates table.")
        conn.execute(
            "INSERT INTO universe_candidates (ticker, name, added_at, sector, issuer_id, market_cap, "
            "profile_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (t, name, clock.iso(now), sector, issuer_id, market_cap, clock.iso(now)),
        )
    else:
        new = {"sector": sector, "issuer_id": issuer_id, "market_cap": market_cap}
        cached = {"sector": row["sector"], "issuer_id": row["issuer_id"],
                  "market_cap": valid_market_cap(row["market_cap"])}
        kept = [k for k, v in new.items() if v is None and cached[k] is not None]
        merged = {k: cached[k] if v is None else v for k, v in new.items()}
        stamp = row["profile_updated_at"] if kept else clock.iso(now)
        conn.execute(
            "UPDATE universe_candidates SET sector=?, issuer_id=?, market_cap=?, profile_updated_at=? "
            "WHERE ticker=?",
            (merged["sector"], merged["issuer_id"], merged["market_cap"], stamp, t),
        )
        if name:
            conn.execute("UPDATE universe_candidates SET name=? WHERE ticker=?", (name, t))
    conn.commit()
    return kept


def universe_company_profiles(conn) -> list[dict]:
    """Cached profile fields used by the hosted-game slate selector."""
    rows = conn.execute(
        "SELECT ticker, name, sector, issuer_id, market_cap, profile_updated_at "
        "FROM universe_candidates ORDER BY ticker"
    ).fetchall()
    return [dict(r) for r in rows]


def merge_dotted_universe_candidates(conn) -> None:
    """Move candidates saved as BRK.B, and their cached metrics, to BRK-B. The earlier `added_at` and any
    metric already under the dashed name win. Prices and past run records keep their names: an older
    watchlist entry may still use the dotted prices."""
    for r in conn.execute(
        "SELECT ticker, name, added_at, sector, issuer_id, market_cap, profile_updated_at "
        "FROM universe_candidates"
    ).fetchall():
        old, new = r["ticker"], dashed_share_class(r["ticker"])
        if old == new:
            continue
        conn.execute(
            "INSERT INTO universe_candidates (ticker, name, added_at, sector, issuer_id, market_cap, "
            "profile_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ticker) DO UPDATE SET added_at=MIN(added_at, excluded.added_at)",
            (new, r["name"], r["added_at"], r["sector"], r["issuer_id"], r["market_cap"],
             r["profile_updated_at"]),
        )
        # Prefer any profile already stored under the dashed ticker; fill gaps from the dotted row.
        conn.execute(
            "UPDATE universe_candidates SET "
            "sector=COALESCE(sector, ?), issuer_id=COALESCE(issuer_id, ?), "
            "market_cap=COALESCE(market_cap, ?), "
            "profile_updated_at=COALESCE(profile_updated_at, ?) WHERE ticker=?",
            (r["sector"], r["issuer_id"], r["market_cap"], r["profile_updated_at"], new),
        )
        conn.execute("UPDATE OR IGNORE universe_metrics SET ticker=? WHERE ticker=?", (new, old))
        conn.execute("DELETE FROM universe_metrics WHERE ticker=?", (old,))
        conn.execute("DELETE FROM universe_candidates WHERE ticker=?", (old,))
    conn.commit()

def universe_candidate_tickers(conn) -> list[str]:
    return [r["ticker"] for r in conn.execute("SELECT ticker FROM universe_candidates ORDER BY ticker")]


def upsert_universe_metrics(conn, rows: list[dict]) -> None:
    """Each row is {"ticker","metric_key","value","category","as_of","source","retrieved_at"}.
    Re-fetching a metric overwrites its prior value and retrieved_at -- there is no history kept
    per metric, only the latest known value (unlike `prices`, which is append-only by date)."""
    conn.executemany(
        "INSERT INTO universe_metrics (ticker, metric_key, value, category, as_of, source, retrieved_at) "
        "VALUES (:ticker, :metric_key, :value, :category, :as_of, :source, :retrieved_at) "
        "ON CONFLICT(ticker, metric_key) DO UPDATE SET value=excluded.value, category=excluded.category, "
        "as_of=excluded.as_of, source=excluded.source, retrieved_at=excluded.retrieved_at",
        rows,
    )
    conn.commit()


def delete_universe_metrics(conn, tickers: list[str], source: str) -> None:
    """Doesn't commit: the caller stores the replacements in the same transaction."""
    conn.executemany("DELETE FROM universe_metrics WHERE ticker=? AND source=?", [(t, source) for t in tickers])


def universe_metrics_wide(conn) -> list[dict]:
    """One dict per candidate ticker: {"ticker", "name", <metric_key>: <value>, ...}. A ticker
    with no cached metrics yet still appears (with just ticker/name) via the LEFT JOIN; a metric
    that was never computed for a given ticker is simply absent from that ticker's dict -- never
    None or 0 (CLAUDE.md section 4)."""
    rows = conn.execute(
        "SELECT c.ticker, c.name, m.metric_key, m.value FROM universe_candidates c "
        "LEFT JOIN universe_metrics m ON m.ticker = c.ticker ORDER BY c.ticker"
    ).fetchall()
    by_ticker: dict[str, dict] = {}
    for r in rows:
        entry = by_ticker.setdefault(r["ticker"], {"ticker": r["ticker"], "name": r["name"]})
        if r["metric_key"] is not None:
            entry[r["metric_key"]] = r["value"]
    return list(by_ticker.values())


def create_universe_run(conn, kind: str, now: datetime) -> int:
    cur = conn.execute("INSERT INTO universe_runs (kind, started_at) VALUES (?, ?)",
                       (kind, clock.iso(now)))
    conn.commit()
    return cur.lastrowid


def finish_universe_run(conn, run_id: int, status: str, notes: str | None, now: datetime) -> None:
    conn.execute("UPDATE universe_runs SET status=?, notes=?, finished_at=? WHERE id=?",
                 (status, notes, clock.iso(now), run_id))
    conn.commit()


def record_universe_ticker(conn, run_id: int, ticker: str, status: str, error: str | None = None) -> None:
    conn.execute("INSERT OR REPLACE INTO universe_run_tickers (run_id, ticker, status, error) VALUES (?, ?, ?, ?)",
                 (run_id, ticker, status, error))
    conn.commit()


def latest_universe_price_as_of(conn) -> date | None:
    """The newest `as_of` date among cached quantitative price signals, or None if none exist.
    Screening uses this to refuse ranking on a slate older than the last NYSE session."""
    row = conn.execute(
        "SELECT MAX(as_of) AS as_of FROM universe_metrics WHERE category='quantitative_risk' AND as_of IS NOT NULL"
    ).fetchone()
    if row is None or row["as_of"] is None:
        return None
    return date.fromisoformat(row["as_of"])


def latest_universe_run(conn, kind: str) -> sqlite3.Row | None:
    """Mirrors `latest_run` above, but filtered to one `universe_runs.kind` ("price" or
    "fundamentals") -- unlike the old `runs` table, universe refreshes have two independent
    cadences (section 5 of the universe/screening pipeline design doc), so "latest" only makes
    sense per kind."""
    return conn.execute("SELECT * FROM universe_runs WHERE kind=? ORDER BY id DESC LIMIT 1",
                        (kind,)).fetchone()
