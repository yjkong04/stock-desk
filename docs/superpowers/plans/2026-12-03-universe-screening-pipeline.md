# Universe + Screening Data Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the batch data pipeline (candidate universe, rate-limited fetchers, cached
metrics) that a future Stock Discovery/Screening page will read from — no UI in this plan.

**Architecture:** A bundled, user-editable CSV defines ~500 candidate tickers. Two independent
batch jobs (`universe_refresh.py --kind price|fundamentals`) populate two new SQLite tables —
cheap price-based signals daily, expensive EDGAR/yfinance fundamentals weekly — mirroring
`nightly.py`'s `Deps`/`run`/`_run` shape and per-ticker failure isolation. A new
`desk/fetch/throttle.py` rate-limits both external APIs, since nothing in this codebase does
that today.

**Tech Stack:** Python 3.13, SQLite (stdlib `sqlite3`), `uv` for dependency/test running,
`pytest`, existing `desk/` modules (`signals.py`, `valuation.py`, `fetch/edgar.py`,
`fetch/prices.py`, `fetch/company.py`, `lock.py`, `clock.py`).

**Spec:** `docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md`

## Global Constraints

- Tests run via `uv run pytest -q` (or `rtk proxy "uv run pytest -q"` if the `rtk` wrapper is
  active in this environment) — never bare `pytest`/`python`, which can hit the wrong
  interpreter on this machine (see `docs/PROJECT_STATUS.md`'s environment note).
- No test may make a live network call (no real EDGAR/yfinance requests) — every fetcher is
  injected via a fake, exactly like `tests/test_nightly.py`'s `Env.deps()` pattern.
- Never silently fill a missing metric with 0 or an average (`CLAUDE.md` §4) — a metric that
  can't be computed for a ticker is simply absent, never written as a row with a fabricated
  value.
- Commit at the smallest independently-correct unit (`CLAUDE.md` §15.6) — one commit per task
  below, after that task's tests pass.
- **Deviation from spec §6, discovered during planning, flagged here for transparency:** the
  spec said to reuse the existing `runs`/`run_tickers` tables with two new `kind` values. That
  table has `CHECK (kind IN ('nightly','retry'))` and `run_tickers`/`summaries`/`proposals`/
  `digests` all hold foreign keys into it — widening that CHECK means recreating a shared,
  heavily-referenced table, which is a disproportionate risk for this sub-project. Task 3 below
  instead adds two small dedicated tables, `universe_runs`/`universe_run_tickers`, identical in
  shape and purpose to `runs`/`run_tickers` but isolated. This means these runs will **not**
  automatically appear on the existing Run Log page (spec §6's "becomes visible there for free"
  claim does not hold) — surfacing them is left to Sub-project B or a small follow-up, not done
  here.

---

### Task 1: Source the S&P 500 candidate list from a real, documented source

**Files:**
- Create: `data/universe/sp500_constituents.csv`
- Create: `tests/test_universe_candidates_file.py`

**Interfaces:**
- Produces: a CSV with header `ticker,name`, one row per S&P 500 constituent, that Task 4's
  `load_candidates()` will parse with `csv.DictReader`.

This is pure data sourcing, not code — but per the spec's §11 risk, it must come from a real,
citable source fetched once and committed, not hand-typed guesses.

- [ ] **Step 1: Fetch the current S&P 500 constituent list**

Use the WebFetch tool against a stable, commonly-used reference for this exact purpose —
Wikipedia's "List of S&P 500 companies" page (`https://en.wikipedia.org/wiki/List_of_S%26P_500_companies`),
which maintains a sourced table of (Symbol, Security) pairs kept current by that article's own
edit history. Extract every row's ticker symbol and company name into a `ticker,name` CSV. Note
in a commit-message comment (not code) which date this snapshot was taken, since constituents
change over time and this file is explicitly meant to be a point-in-time, user-replaceable list
per the spec.

- [ ] **Step 2: Normalize and write the file**

Run every extracted ticker through `desk.db.normalize_ticker` logic (uppercase, strip, must match
`^[A-Z][A-Z0-9.\-]{0,9}$`) before writing — any ticker that fails this (a small number of S&P 500
tickers use a dot, e.g. `BRK.B`, which `normalize_ticker`'s regex already allows) stays in the
file as-is since the regex permits it; anything that doesn't match at all should be logged and
skipped rather than silently included broken. Write the final file to
`data/universe/sp500_constituents.csv` with a `ticker,name` header.

- [ ] **Step 3: Write the verifying test**

```python
import csv
from pathlib import Path

from desk import db

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "universe" / "sp500_constituents.csv"


def test_candidate_file_has_header_and_rows():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows, "candidate file is empty"
    assert set(rows[0].keys()) == {"ticker", "name"}


def test_candidate_file_tickers_are_unique_and_normalizable():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    tickers = [db.normalize_ticker(r["ticker"]) for r in rows]
    assert len(tickers) == len(set(tickers)), "duplicate tickers in candidate file"
    assert 400 <= len(tickers) <= 600, f"expected roughly 500 S&P 500 constituents, got {len(tickers)}"


def test_candidate_file_rows_have_nonempty_names():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    assert all(r["name"].strip() for r in rows)
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_universe_candidates_file.py -v`
Expected: all 3 PASS. If the uniqueness or count assertion fails, fix the CSV (not the test) —
these numbers describe reality, they aren't tunable constants.

- [ ] **Step 5: Commit**

```bash
git add data/universe/sp500_constituents.csv tests/test_universe_candidates_file.py
git commit -m "feat(data): source S&P 500 constituent list for the screening universe"
```

---

### Task 2: Rate limiter with backoff (`desk/fetch/throttle.py`)

**Files:**
- Create: `desk/fetch/throttle.py`
- Test: `tests/test_throttle.py`

**Interfaces:**
- Produces: `RateLimiter(calls_per_second: float, clock=time.monotonic, sleep=time.sleep)` with
  method `.wait() -> None`; `call_with_backoff(fn, *args, max_attempts=3, base_delay=1.0,
  sleep=time.sleep, retryable=(Exception,), **kwargs)`. Both are used, unmodified, by Task 4/5's
  `universe_refresh.py`.

- [ ] **Step 1: Write the failing tests**

```python
from desk.fetch import throttle


class FakeClock:
    def __init__(self, start=0.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def test_rate_limiter_does_not_sleep_on_first_call():
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=FakeClock(), sleep=sleeps.append)
    limiter.wait()
    assert sleeps == []


def test_rate_limiter_sleeps_remaining_interval_on_fast_second_call():
    clock = FakeClock()
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=clock, sleep=sleeps.append)  # min interval 0.5s
    limiter.wait()
    clock.advance(0.1)  # only 0.1s elapsed, need 0.5s between calls
    limiter.wait()
    assert sleeps == [0.4]


def test_rate_limiter_does_not_sleep_if_enough_time_already_passed():
    clock = FakeClock()
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=clock, sleep=sleeps.append)
    limiter.wait()
    clock.advance(1.0)  # well over the 0.5s minimum interval
    limiter.wait()
    assert sleeps == []


def test_call_with_backoff_returns_first_success():
    assert throttle.call_with_backoff(lambda: 42, sleep=lambda s: None) == 42


def test_call_with_backoff_retries_then_succeeds():
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 2:
            raise ConnectionError("boom")
        return "ok"

    sleeps = []
    result = throttle.call_with_backoff(flaky, max_attempts=3, base_delay=1.0, sleep=sleeps.append,
                                        retryable=(ConnectionError,))
    assert result == "ok"
    assert len(attempts) == 2
    assert sleeps == [1.0]  # base_delay * 2**0 before the second attempt


def test_call_with_backoff_raises_after_exhausting_attempts():
    def always_fails():
        raise ConnectionError("boom")

    import pytest
    with pytest.raises(ConnectionError):
        throttle.call_with_backoff(always_fails, max_attempts=3, base_delay=0.01,
                                   sleep=lambda s: None, retryable=(ConnectionError,))


def test_call_with_backoff_does_not_catch_non_retryable_exceptions():
    def type_error():
        raise TypeError("not retryable")

    import pytest
    with pytest.raises(TypeError):
        throttle.call_with_backoff(type_error, sleep=lambda s: None, retryable=(ConnectionError,))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_throttle.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'desk.fetch.throttle'`

- [ ] **Step 3: Implement**

```python
"""Rate limiting and retry-with-backoff for external APIs (EDGAR, yfinance) that don't publish
a safe request rate this codebase can rely on. Used only by `universe_refresh.py` -- the
watchlist-scale fetchers in `desk/fetch/edgar.py`/`company.py` stay untouched since 25 tickers
at a time was never the problem this exists to solve.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import TypeVar

T = TypeVar("T")


class RateLimiter:
    """Blocks in `.wait()` just long enough to keep calls at or below `calls_per_second`,
    measured from the start of the previous call this instance made. The first call never
    waits -- there's nothing before it to space out from."""

    def __init__(self, calls_per_second: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self._min_interval = 1.0 / calls_per_second
        self._clock = clock
        self._sleep = sleep
        self._last_call: float | None = None

    def wait(self) -> None:
        now = self._clock()
        if self._last_call is not None:
            remaining = self._min_interval - (now - self._last_call)
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_call = now


def call_with_backoff(fn: Callable[..., T], *args,
                       max_attempts: int = 3, base_delay: float = 1.0,
                       sleep: Callable[[float], None] = time.sleep,
                       retryable: Sequence[type[BaseException]] = (Exception,),
                       **kwargs) -> T:
    """Call `fn(*args, **kwargs)`, retrying up to `max_attempts` total attempts on any exception
    matching `retryable`, with exponential backoff (`base_delay * 2 ** attempt_index` between
    attempts). Any other exception propagates immediately -- only transient-looking failures
    (timeouts, 5xx/429 HTTP errors, connection errors) belong in `retryable`, never everything.
    Re-raises the last failure if every attempt is exhausted."""
    last_exc: BaseException | None = None
    for attempt in range(max_attempts):
        try:
            return fn(*args, **kwargs)
        except tuple(retryable) as e:
            last_exc = e
            if attempt < max_attempts - 1:
                sleep(base_delay * (2 ** attempt))
    assert last_exc is not None  # max_attempts >= 1 guarantees at least one exception was caught
    raise last_exc
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_throttle.py -v`
Expected: all 7 PASS

- [ ] **Step 5: Commit**

```bash
git add desk/fetch/throttle.py tests/test_throttle.py
git commit -m "feat(data): add rate limiter and retry-with-backoff for external API fetchers"
```

---

### Task 3: New schema and DB functions for candidates and metrics

**Files:**
- Modify: `desk/db.py` (add to `SCHEMA` string; add new functions near the existing `prices`/
  `runs` sections)
- Test: `tests/test_db.py` (add new test functions)

**Interfaces:**
- Produces:
  - `db.upsert_universe_candidates(conn, rows: list[dict], now: datetime) -> None` where each row
    is `{"ticker": str, "name": str}`
  - `db.universe_candidate_tickers(conn) -> list[str]`
  - `db.upsert_universe_metrics(conn, rows: list[dict]) -> None` where each row is
    `{"ticker": str, "metric_key": str, "value": float, "category": str, "as_of": str | None,
    "source": str, "retrieved_at": str}`
  - `db.universe_metrics_wide(conn) -> list[dict]` — one dict per candidate ticker,
    `{"ticker": ..., "name": ..., <metric_key>: <value>, ...}` with missing metrics simply
    absent from the dict
  - `db.create_universe_run(conn, kind: str, now: datetime) -> int` (`kind` is `"price"` or
    `"fundamentals"`)
  - `db.finish_universe_run(conn, run_id: int, status: str, notes: str | None, now: datetime) -> None`
  - `db.record_universe_ticker(conn, run_id: int, ticker: str, status: str, error: str | None = None) -> None`
- Consumes: `desk.clock.iso`, `desk.clock.utcnow` (both already exist, unchanged)

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_db.py`:

```python
from datetime import datetime, timezone

UTC = timezone.utc


def test_upsert_universe_candidates_inserts_and_preserves_added_at_on_update(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    first = datetime(2026, 1, 1, tzinfo=UTC)
    second = datetime(2026, 1, 8, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple Inc."}], first)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple Inc. (renamed)"}], second)
    row = conn.execute("SELECT * FROM universe_candidates WHERE ticker='AAPL'").fetchone()
    assert row["name"] == "Apple Inc. (renamed)"
    assert row["added_at"] == db.clock.iso(first)  # added_at never changes on re-upsert


def test_universe_candidate_tickers_returns_sorted_list(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "MSFT", "name": "Microsoft"},
                                         {"ticker": "AAPL", "name": "Apple"}], now)
    assert db.universe_candidate_tickers(conn) == ["AAPL", "MSFT"]


def test_upsert_universe_metrics_round_trips_and_overwrites(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    row = {"ticker": "AAPL", "metric_key": "net_margin", "value": 0.25, "category": "profitability",
           "as_of": "2026-09-30", "source": "edgar", "retrieved_at": "2026-12-01T00:00:00+00:00"}
    db.upsert_universe_metrics(conn, [row])
    db.upsert_universe_metrics(conn, [{**row, "value": 0.30}])  # re-fetch with a new value
    got = conn.execute("SELECT value FROM universe_metrics WHERE ticker='AAPL' AND metric_key='net_margin'").fetchone()
    assert got["value"] == 0.30


def test_universe_metrics_wide_omits_missing_metrics_never_fills_zero(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    db.upsert_universe_candidates(conn, [{"ticker": "AAPL", "name": "Apple"},
                                         {"ticker": "MSFT", "name": "Microsoft"}], now)
    db.upsert_universe_metrics(conn, [{"ticker": "AAPL", "metric_key": "net_margin", "value": 0.25,
                                       "category": "profitability", "as_of": "2026-09-30",
                                       "source": "edgar", "retrieved_at": "2026-12-01T00:00:00+00:00"}])
    wide = {row["ticker"]: row for row in db.universe_metrics_wide(conn)}
    assert wide["AAPL"]["net_margin"] == 0.25
    assert "net_margin" not in wide["MSFT"]  # absent, not 0 or None


def test_universe_run_lifecycle_records_tickers(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    run_id = db.create_universe_run(conn, "price", now)
    db.record_universe_ticker(conn, run_id, "AAPL", "ok")
    db.record_universe_ticker(conn, run_id, "XYZ", "failed", "no price data")
    db.finish_universe_run(conn, run_id, "partial", "1 ticker failed", now)
    run = conn.execute("SELECT * FROM universe_runs WHERE id=?", (run_id,)).fetchone()
    assert run["kind"] == "price" and run["status"] == "partial"
    tickers = {r["ticker"]: r["status"] for r in
               conn.execute("SELECT * FROM universe_run_tickers WHERE run_id=?", (run_id,))}
    assert tickers == {"AAPL": "ok", "XYZ": "failed"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_db.py -k universe -v`
Expected: FAIL — `AttributeError: module 'desk.db' has no attribute 'upsert_universe_candidates'`

- [ ] **Step 3: Add the schema**

In `desk/db.py`, append to the `SCHEMA` string (after the existing `research_notes` table):

```sql
CREATE TABLE IF NOT EXISTS universe_candidates (
  ticker TEXT PRIMARY KEY, name TEXT NOT NULL, added_at TEXT NOT NULL);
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
```

These are brand-new tables (`CREATE TABLE IF NOT EXISTS` is sufficient for both fresh and
existing databases) — no `_migrate()` change needed, unlike the earlier `adj_close` column
addition.

- [ ] **Step 4: Add the functions**

In `desk/db.py`, add a new section after the existing `# --- runs ---` section:

```python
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
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_db.py -k universe -v`
Expected: all 5 new tests PASS

- [ ] **Step 6: Run the full test suite to check for regressions**

Run: `uv run pytest -q`
Expected: all existing tests still pass (adding tables/functions should not affect anything else)

- [ ] **Step 7: Commit**

```bash
git add desk/db.py tests/test_db.py
git commit -m "feat(data): add universe_candidates/universe_metrics schema and accessors"
```

---

### Task 4: `universe_refresh.py --kind price`

**Files:**
- Create: `universe_refresh.py` (repo root, alongside `nightly.py`)
- Create: `tests/test_universe_refresh.py`

**Interfaces:**
- Consumes: `desk.db.{upsert_universe_candidates, universe_candidate_tickers, upsert_prices,
  last_price_date, create_universe_run, record_universe_ticker, finish_universe_run}`,
  `desk.signals.compute_for_ticker(conn, ticker, day) -> dict | None`, `desk.lock.{acquire,
  release}`, `desk.clock.{utcnow, iso}`, `desk.config.{DATA_DIR, PRICE_HISTORY_DAYS}`
- Produces (used by Task 5 and the launchd task):
  - `load_candidates(path=CANDIDATES_PATH) -> list[dict]`
  - `Deps` dataclass with field `fetch_prices: Callable = prices.fetch_prices`
  - `default_deps() -> Deps`
  - `run_price(*, now: datetime, db_path, lock_path, deps: Deps) -> str` (returns `"ok"`,
    `"partial"`, `"failed"`, or `"locked"`)
  - Module constants: `CANDIDATES_PATH`, `PRICE_LOCK_PATH`, `FUNDAMENTALS_LOCK_PATH` (the latter
    unused until Task 5, defined now so both tasks don't fight over where it lives)

- [ ] **Step 1: Write the failing tests**

```python
from datetime import date, datetime, timezone
from pathlib import Path

import universe_refresh
from desk import clock, db

UTC = timezone.utc
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _write_candidates_csv(path: Path) -> None:
    path.write_text("ticker,name\nAAA,Alpha Co\nBBB,Beta Co\n")


def fake_fetch_prices(tickers, start, end):
    rows = []
    d = start
    while d <= end:
        for t in tickers:
            rows.append({"ticker": t, "date": d.isoformat(), "open": 100.0, "close": 101.0, "source": "test"})
        d = date.fromordinal(d.toordinal() + 1)
    return rows, []


def fake_fetch_prices_one_fails(tickers, start, end):
    rows, failed = fake_fetch_prices([t for t in tickers if t != "BBB"], start, end)
    return rows, failed + (["BBB"] if "BBB" in tickers else [])


def test_price_refresh_populates_metrics_for_every_candidate(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    conn = db.connect(db_path)
    conn.close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    assert status == "partial"  # not enough history yet for signals.compute_for_ticker to return non-None

    conn = db.connect(db_path)
    tickers_with_metrics = {r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM universe_metrics")}
    # With only one day of fetched history, signals.compute_for_ticker returns None (not enough
    # closes) -- this test's job is to prove the run completes and records that honestly, not to
    # fabricate enough history for every signal to compute. See the next test for the full case.
    assert tickers_with_metrics == set()
    run = conn.execute("SELECT * FROM universe_runs").fetchone()
    assert run["kind"] == "price"
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses == {"AAA": "failed", "BBB": "failed"}


def test_price_refresh_with_enough_history_computes_signals(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "momentum_21d" in wide["AAA"]
    assert "momentum_21d" in wide["BBB"]


def test_price_refresh_records_failed_ticker_without_aborting_others(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)
    monkeypatch.setattr(universe_refresh.config, "PRICE_HISTORY_DAYS", 90)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(fetch_prices=fake_fetch_prices_one_fails)
    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=tmp_path / "p.lock", deps=deps)
    assert status == "partial"

    conn = db.connect(db_path)
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses["BBB"] == "failed"
    assert statuses["AAA"] == "ok"
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "momentum_21d" in wide["AAA"]
    assert "momentum_21d" not in wide["BBB"]


def test_price_refresh_respects_lock(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()
    lock_path = tmp_path / "p.lock"
    lock_path.write_text(clock.iso(NOW))  # pretend a run is already in progress

    status = universe_refresh.run_price(now=NOW, db_path=db_path, lock_path=lock_path,
                                        deps=universe_refresh.Deps(fetch_prices=fake_fetch_prices))
    assert status == "locked"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_universe_refresh.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'universe_refresh'`

- [ ] **Step 3: Implement**

```python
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
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Callable

from desk import clock, config, db, lock, signals
from desk.fetch import prices

CANDIDATES_PATH = config.DATA_DIR / "universe" / "sp500_constituents.csv"
PRICE_LOCK_PATH = config.DATA_DIR / "universe_price.lock"
FUNDAMENTALS_LOCK_PATH = config.DATA_DIR / "universe_fundamentals.lock"


def load_candidates(path: Path = CANDIDATES_PATH) -> list[dict]:
    with open(path, newline="") as f:
        return [{"ticker": db.normalize_ticker(row["ticker"]), "name": row["name"]}
                for row in csv.DictReader(f)]


@dataclass
class Deps:
    fetch_prices: Callable = prices.fetch_prices


def default_deps() -> Deps:
    return Deps()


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
        candidates = load_candidates()
        db.upsert_universe_candidates(conn, candidates, now)
        tickers = db.universe_candidate_tickers(conn)
        run_id = db.create_universe_run(conn, "price", now)
        day = now.date()

        by_start: dict = {}
        for t in tickers:
            last = db.last_price_date(conn, t)
            start = (day - timedelta(days=config.PRICE_HISTORY_DAYS) if last is None
                     else min(last + timedelta(days=1), day - timedelta(days=10)))
            by_start.setdefault(start, []).append(t)
        rows_all, failed_fetch = [], []
        for start, ts in by_start.items():
            r, f = deps.fetch_prices(ts, start, day)
            rows_all += r
            failed_fetch += f
        db.upsert_prices(conn, rows_all)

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
        print("fundamentals refresh not implemented yet", file=sys.stderr)
        return 1
    print(f"{clock.iso(now)} universe_refresh --kind {args.kind}: {status}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_universe_refresh.py -v`
Expected: all 5 PASS

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all tests pass, no regressions

- [ ] **Step 6: Commit**

```bash
git add universe_refresh.py tests/test_universe_refresh.py
git commit -m "feat(data): add universe_refresh.py --kind price (daily candidate price/signal refresh)"
```

---

### Task 5: `universe_refresh.py --kind fundamentals`

**Files:**
- Modify: `universe_refresh.py`
- Modify: `desk/config.py` (add two rate constants)
- Modify: `tests/test_universe_refresh.py`

**Interfaces:**
- Consumes: `desk.fetch.edgar.Edgar.fundamentals(ticker) -> dict`,
  `desk.fetch.company.overview(ticker, *, loader=None) -> dict`,
  `desk.valuation.compute_ratios(fundamentals, market_cap) -> dict[str, dict]` (each value has
  `"value"`, `"category"`, `"as_of"`, per the existing module), `desk.fetch.throttle.{RateLimiter,
  call_with_backoff}` from Task 2.
- Produces: `Deps.edgar`, `Deps.company_overview`, `Deps.edgar_limiter`, `Deps.yfinance_limiter`
  fields (extending Task 4's `Deps`); `run_fundamentals(*, now, db_path, lock_path, deps) -> str`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_universe_refresh.py`:

```python
class FakeEdgar:
    def __init__(self, fundamentals_by_ticker: dict, missing: set = frozenset()):
        self.fundamentals_by_ticker = fundamentals_by_ticker
        self.missing = missing

    def fundamentals(self, ticker):
        if ticker in self.missing:
            from desk.fetch.edgar import EdgarError
            raise EdgarError(f"{ticker} not found in the SEC ticker list.")
        return self.fundamentals_by_ticker.get(ticker, {})


def _fundamentals_row(revenue=1000.0, net_income=100.0):
    return {"revenue": {"value": revenue, "period_end": "2026-09-30"},
            "net_income": {"value": net_income, "period_end": "2026-09-30"}}


def test_fundamentals_refresh_populates_ratios_and_market_cap(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": _fundamentals_row(), "BBB": _fundamentals_row()}),
        company_overview=lambda t: {"market_cap": 5_000_000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "ok"

    conn = db.connect(db_path)
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert wide["AAA"]["net_margin"] == 0.1  # net_income/revenue = 100/1000
    assert wide["AAA"]["market_cap"] == 5_000_000.0


def test_fundamentals_refresh_records_sec_coverage_gap_without_aborting(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()

    deps = universe_refresh.Deps(
        edgar=FakeEdgar({"AAA": _fundamentals_row()}, missing={"BBB"}),
        company_overview=lambda t: {"market_cap": 5_000_000.0},
        edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
        yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
    )
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=tmp_path / "f.lock", deps=deps)
    assert status == "partial"

    conn = db.connect(db_path)
    statuses = {r["ticker"]: r["status"] for r in conn.execute("SELECT * FROM universe_run_tickers")}
    assert statuses == {"AAA": "ok", "BBB": "failed"}
    wide = {r["ticker"]: r for r in db.universe_metrics_wide(conn)}
    assert "net_margin" not in wide["BBB"]


def test_fundamentals_refresh_respects_lock(tmp_path, monkeypatch):
    csv_path = tmp_path / "candidates.csv"
    _write_candidates_csv(csv_path)
    monkeypatch.setattr(universe_refresh, "CANDIDATES_PATH", csv_path)

    db_path = tmp_path / "desk.db"
    db.connect(db_path).close()
    lock_path = tmp_path / "f.lock"
    lock_path.write_text(clock.iso(NOW))

    deps = universe_refresh.Deps(edgar=FakeEdgar({}),
                                 edgar_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None),
                                 yfinance_limiter=universe_refresh.throttle.RateLimiter(1000.0, sleep=lambda s: None))
    status = universe_refresh.run_fundamentals(now=NOW, db_path=db_path, lock_path=lock_path, deps=deps)
    assert status == "locked"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_universe_refresh.py -k fundamentals -v`
Expected: FAIL — `TypeError: Deps.__init__() got an unexpected keyword argument 'edgar'`

- [ ] **Step 3: Implement**

In `desk/config.py`, add near the other constants:

```python
UNIVERSE_EDGAR_CALLS_PER_SECOND = 2.0
UNIVERSE_YFINANCE_CALLS_PER_SECOND = 1.0
```

In `universe_refresh.py`:

```python
# add to imports
from desk import valuation
from desk.fetch import company, throttle
from desk.fetch.edgar import Edgar

# replace the Deps class with:
@dataclass
class Deps:
    fetch_prices: Callable = prices.fetch_prices
    edgar: Edgar | None = None
    company_overview: Callable = company.overview
    edgar_limiter: "throttle.RateLimiter | None" = None
    yfinance_limiter: "throttle.RateLimiter | None" = None


def default_deps() -> Deps:
    try:
        edgar = Edgar(config.SEC_USER_AGENT)
    except Exception:
        edgar = None
    return Deps(edgar=edgar,
                edgar_limiter=throttle.RateLimiter(config.UNIVERSE_EDGAR_CALLS_PER_SECOND),
                yfinance_limiter=throttle.RateLimiter(config.UNIVERSE_YFINANCE_CALLS_PER_SECOND))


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
        candidates = load_candidates()
        db.upsert_universe_candidates(conn, candidates, now)
        tickers = db.universe_candidate_tickers(conn)
        run_id = db.create_universe_run(conn, "fundamentals", now)

        ok = 0
        metric_rows = []
        retrieved = clock.iso(now)
        for t in tickers:
            try:
                deps.edgar_limiter.wait()
                fundamentals = throttle.call_with_backoff(
                    deps.edgar.fundamentals, t, retryable=(ConnectionError, TimeoutError))
                deps.yfinance_limiter.wait()
                overview = throttle.call_with_backoff(deps.company_overview, t)
                market_cap = overview.get("market_cap")
                ratios = valuation.compute_ratios(fundamentals, market_cap)
                for key, ratio in ratios.items():
                    metric_rows.append({"ticker": t, "metric_key": key, "value": ratio["value"],
                                        "category": ratio["category"], "as_of": ratio["as_of"],
                                        "source": "edgar", "retrieved_at": retrieved})
                if market_cap is not None:
                    metric_rows.append({"ticker": t, "metric_key": "market_cap", "value": market_cap,
                                        "category": "market_cap", "as_of": None,
                                        "source": "yfinance", "retrieved_at": retrieved})
                db.record_universe_ticker(conn, run_id, t, "ok")
                ok += 1
            except Exception as e:
                db.record_universe_ticker(conn, run_id, t, "failed", f"{type(e).__name__}: {str(e)[:200]}")
        db.upsert_universe_metrics(conn, metric_rows)

        status = "ok" if ok == len(tickers) else ("failed" if ok == 0 else "partial")
        if not tickers:
            status = "failed"
        db.finish_universe_run(conn, run_id, status, None, clock.utcnow())
        return status
    finally:
        conn.close()
```

Also update `main()`'s fundamentals branch (currently a stub from Task 4):

```python
    if args.kind == "price":
        status = run_price(now=now, db_path=config.DB_PATH, lock_path=PRICE_LOCK_PATH, deps=default_deps())
    else:
        status = run_fundamentals(now=now, db_path=config.DB_PATH, lock_path=FUNDAMENTALS_LOCK_PATH,
                                  deps=default_deps())
```

(remove the `print(..., file=sys.stderr); return 1` stub entirely)

Note `deps.edgar.fundamentals`'s `call_with_backoff` call narrows `retryable` to
`(ConnectionError, TimeoutError)` rather than the default `(Exception,)` — `Edgar.fundamentals`
raises `EdgarError` for a ticker with no SEC coverage, and retrying that is pointless (retrying
won't change whether SEC has ever heard of this ticker); it should propagate immediately to the
outer `except Exception` so the ticker is recorded as failed and the run moves on, not retried
three times first. `company_overview`'s call is left with the default `retryable` for
consistency/future tuning, but note `company.overview` already swallows its own exceptions
internally per its docstring, so in practice `call_with_backoff` never actually triggers a retry
there today.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_universe_refresh.py -v`
Expected: all 8 tests (5 from Task 4 + 3 new) PASS

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass

- [ ] **Step 6: Commit**

```bash
git add universe_refresh.py desk/config.py tests/test_universe_refresh.py
git commit -m "feat(data): add universe_refresh.py --kind fundamentals (weekly EDGAR/market-cap refresh)"
```

---

### Task 6: Real-data timing check (manual verification, not a unit test)

**Files:**
- Modify: `docs/data_sources.md` (new subsection — not `docs/modeling_methodology.md`, since this
  is infra timing, not a model result)

**Interfaces:** none — this task runs existing code against real external APIs and records what
happened. No new production code.

This directly addresses spec §11's flagged risk: the 15-20 minute estimate was never checked
against the real EDGAR/yfinance endpoints. Running the full ~500-ticker list before knowing
whether the estimate is even roughly right risks a very long, possibly-rate-limited first run.

- [ ] **Step 1: Build a 50-ticker subset candidate file**

```bash
head -n 51 data/universe/sp500_constituents.csv > /tmp/sp500_subset_50.csv
```

(51 to keep the header plus 50 data rows.)

- [ ] **Step 2: Point a throwaway database at the subset and time the fundamentals refresh**

```bash
mkdir -p /tmp/universe_timing_check/data
DESK_DATA_DIR=/tmp/universe_timing_check/data uv run python -c "
import time
import universe_refresh
universe_refresh.CANDIDATES_PATH = '/tmp/sp500_subset_50.csv'
from desk import config, clock
start = time.monotonic()
status = universe_refresh.run_fundamentals(now=clock.utcnow(), db_path=config.DB_PATH,
                                           lock_path=config.DATA_DIR / 'f.lock', deps=universe_refresh.default_deps())
elapsed = time.monotonic() - start
print(f'status={status} elapsed={elapsed:.1f}s for 50 tickers')
"
```

This requires a real `SEC_USER_AGENT` set in `.env` (already required for any EDGAR usage in
this project) and a live network connection. It will make real requests to SEC EDGAR and
yfinance — run it once, deliberately, not in a loop.

- [ ] **Step 3: Record the result**

Append a new subsection to `docs/data_sources.md`, under the existing "## Company filings /
fundamentals" → "### SEC EDGAR" section:

```markdown
### Universe fundamentals refresh — real timing check (date of check)

Ran `universe_refresh.run_fundamentals` against a real 50-ticker subset of
`data/universe/sp500_constituents.csv`, with `UNIVERSE_EDGAR_CALLS_PER_SECOND=2.0` and
`UNIVERSE_YFINANCE_CALLS_PER_SECOND=1.0` (the defaults in `desk/config.py`). Result: `<status>`
in `<elapsed>` seconds for 50 tickers (`<per-ticker>` seconds/ticker). Extrapolating linearly to
~500 tickers: `~<extrapolated>` minutes. <Note here whether any tickers failed, and why, if so —
e.g. "`<ticker>` failed with EdgarError, expected: a known non-equity/ADR not covered by SEC's
ticker list."> <State whether this confirms or revises the spec's original 15-20 minute estimate
for a full run, and if revised, update `UNIVERSE_EDGAR_CALLS_PER_SECOND`/
`UNIVERSE_YFINANCE_CALLS_PER_SECOND` in `desk/config.py` accordingly before running the full
list for the first time.>
```

Fill in every `<...>` placeholder with the real numbers this run produced — this step cannot be
completed without actually running Step 2 first.

- [ ] **Step 4: Commit the recorded finding**

```bash
git add docs/data_sources.md
git commit -m "docs: record real-data timing check for the universe fundamentals refresh"
```

---

### Task 7: launchd scheduling (write-only, no auto-activation)

**Files:**
- Modify: `scripts/install_launchd.py`
- Modify: `tests/test_install_launchd.py`

**Interfaces:**
- Produces: `render_universe_price_plist(project, uv, path_env) -> bytes`,
  `render_universe_fundamentals_plist(project, uv, path_env) -> bytes` (a shared private helper,
  `_render_job_plist`, backs all three renderers including the existing `render_plist`, which
  keeps its exact current signature/behavior so no caller/test of it needs to change).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_install_launchd.py`:

```python
def test_universe_price_plist_runs_daily_at_one_am():
    data = plistlib.loads(install_launchd.render_universe_price_plist(Path("/p/stock-desk"), "/u/uv", "/a:/b"))
    assert data["Label"] == "com.stockdesk.universe-price"
    assert data["ProgramArguments"] == ["/u/uv", "run", "--project", "/p/stock-desk", "python",
                                        "/p/stock-desk/universe_refresh.py", "--kind", "price"]
    assert data["StartCalendarInterval"] == [{"Hour": 1, "Minute": 0}]


def test_universe_fundamentals_plist_runs_weekly_sunday_at_two_am():
    data = plistlib.loads(install_launchd.render_universe_fundamentals_plist(Path("/p/stock-desk"), "/u/uv", "/a:/b"))
    assert data["Label"] == "com.stockdesk.universe-fundamentals"
    assert data["ProgramArguments"] == ["/u/uv", "run", "--project", "/p/stock-desk", "python",
                                        "/p/stock-desk/universe_refresh.py", "--kind", "fundamentals"]
    assert data["StartCalendarInterval"] == [{"Weekday": 0, "Hour": 2, "Minute": 0}]


def test_main_writes_all_three_plists(fake_env, capsys):
    assert install_launchd.main() == 0
    for label in ("com.stockdesk.nightly", "com.stockdesk.universe-price", "com.stockdesk.universe-fundamentals"):
        out = fake_env / "launchd" / f"{label}.plist"
        assert out.exists(), f"missing {label}.plist"
    printed = capsys.readouterr().out
    assert "com.stockdesk.universe-price" in printed
    assert "com.stockdesk.universe-fundamentals" in printed
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_install_launchd.py -v`
Expected: FAIL — `AttributeError: module 'scripts.install_launchd' has no attribute 'render_universe_price_plist'`

- [ ] **Step 3: Implement**

In `scripts/install_launchd.py`, replace the existing `render_plist` function with this plus two
new renderers, and update `main()`'s plist-writing block (the loop that currently writes a
single `out = ROOT / "launchd" / f"{LABEL}.plist"`):

```python
def _render_job_plist(label: str, project: Path, uv: str, path_env: str, *,
                      script: str, extra_args: list[str], calendar_interval: list[dict],
                      log_stem: str) -> bytes:
    return plistlib.dumps({
        "Label": label,
        "ProgramArguments": [uv, "run", "--project", str(project), "python", str(project / script)] + extra_args,
        "WorkingDirectory": str(project),
        "StartCalendarInterval": calendar_interval,
        "EnvironmentVariables": {"PATH": path_env},
        "StandardOutPath": str(project / "data" / "logs" / f"{log_stem}.log"),
        "StandardErrorPath": str(project / "data" / "logs" / f"{log_stem}.err.log"),
    })


def render_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(LABEL, project, uv, path_env, script="nightly.py", extra_args=[],
                             calendar_interval=[{"Hour": 0, "Minute": 0}, {"Hour": 10, "Minute": 0}],
                             log_stem="nightly")


UNIVERSE_PRICE_LABEL = "com.stockdesk.universe-price"
UNIVERSE_FUNDAMENTALS_LABEL = "com.stockdesk.universe-fundamentals"


def render_universe_price_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(UNIVERSE_PRICE_LABEL, project, uv, path_env, script="universe_refresh.py",
                             extra_args=["--kind", "price"], calendar_interval=[{"Hour": 1, "Minute": 0}],
                             log_stem="universe-price")


def render_universe_fundamentals_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(UNIVERSE_FUNDAMENTALS_LABEL, project, uv, path_env, script="universe_refresh.py",
                             extra_args=["--kind", "fundamentals"],
                             calendar_interval=[{"Weekday": 0, "Hour": 2, "Minute": 0}],
                             log_stem="universe-fundamentals")
```

In `main()`, replace the current single-plist write-and-print block:

```python
    out = ROOT / "launchd" / f"{LABEL}.plist"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(render_plist(ROOT, uv, path_env))
    print(f"Wrote {out}\n")
```

with:

```python
    jobs = [(LABEL, render_plist(ROOT, uv, path_env)),
           (UNIVERSE_PRICE_LABEL, render_universe_price_plist(ROOT, uv, path_env)),
           (UNIVERSE_FUNDAMENTALS_LABEL, render_universe_fundamentals_plist(ROOT, uv, path_env))]
    (ROOT / "launchd").mkdir(exist_ok=True)
    for label, data in jobs:
        out = ROOT / "launchd" / f"{label}.plist"
        out.write_bytes(data)
        print(f"Wrote {out}")
    print()
```

Then update every later line in `main()` that prints a single `~/Library/LaunchAgents/{LABEL}.plist`
instruction (the "To turn the schedule on"/"To turn it off" blocks) to loop over `jobs` and print
one `cp`/`bootout`/`bootstrap`/`rm` line per `label`, instead of the single hardcoded `LABEL`
line it currently has. The timezone-note check (`tz not in {"EST", "EDT"}`) and its message stay
exactly as-is — it's informational for all three jobs equally, no per-job change needed there.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_install_launchd.py -v`
Expected: all tests (existing + 3 new) PASS

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass

- [ ] **Step 6: Commit**

```bash
git add scripts/install_launchd.py tests/test_install_launchd.py
git commit -m "feat(ops): write launchd plists for daily/weekly universe refresh jobs (write-only, not activated)"
```

---

### Task 8: Update project documentation

**Files:**
- Modify: `docs/data_sources.md`
- Modify: `docs/PROJECT_STATUS.md`

**Interfaces:** none — documentation only.

- [ ] **Step 1: Update `docs/data_sources.md`**

Add a new top-level section (after "## Company filings / fundamentals", before "## News"):

```markdown
## Screening universe (Phase 4, Sub-project A)

- **Candidate list**: `data/universe/sp500_constituents.csv`, a bundled, user-editable snapshot
  of S&P 500 constituents (sourced once from Wikipedia's "List of S&P 500 companies" — see that
  file's commit history for the snapshot date). Replacing this file changes what gets screened;
  it is not fetched live.
- **Refresh cadence**: price-based signals daily (`universe_refresh.py --kind price`),
  fundamentals + market cap weekly (`universe_refresh.py --kind fundamentals`) — see
  `docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md` section 5 for why
  these differ.
- **Rate limiting**: `desk/fetch/throttle.py`, defaults in `desk/config.py`
  (`UNIVERSE_EDGAR_CALLS_PER_SECOND`, `UNIVERSE_YFINANCE_CALLS_PER_SECOND`) — tune these if the
  real-data timing check (recorded above) showed the defaults were wrong.
- **Scheduling**: `scripts/install_launchd.py` writes (but does not activate)
  `com.stockdesk.universe-price` and `com.stockdesk.universe-fundamentals` launchd jobs, mirroring
  the existing nightly job's opt-in activation step.
- **Run tracking**: `universe_runs`/`universe_run_tickers` — dedicated tables, deliberately kept
  separate from the existing `runs`/`run_tickers` (which have a `CHECK` constraint on `kind` and
  several other tables' foreign keys into them) rather than widened to cover this. These do not
  currently appear on the Run Log page; see the implementation plan's note on this deviation.
```

- [ ] **Step 2: Update `docs/PROJECT_STATUS.md`**

Add a new entry under "## Completed milestones" (or a new "## Phase 4" section if none exists
yet by the time this task runs — check the file's current structure first, since other work may
have added sections since this plan was written):

```markdown
- [x] **Universe + screening data pipeline** (Phase 4, Sub-project A): `universe_refresh.py`
  (`--kind price` daily, `--kind fundamentals` weekly) populates `universe_candidates`/
  `universe_metrics` for the bundled S&P 500 candidate list, reusing `desk/signals.py` and
  `desk/valuation.py` unchanged. New `desk/fetch/throttle.py` rate-limits EDGAR/yfinance calls
  that were previously unthrottled. No UI yet — this is the data layer Sub-project B (the
  Screening page) will be built against via `db.universe_metrics_wide()`. See
  `docs/superpowers/specs/2026-12-03-universe-screening-pipeline-design.md`.
```

Also update "## Next recommended task" to point at Sub-project B (the Screening page UI) as the
natural next step, now that this pipeline exists for it to read from.

- [ ] **Step 3: Commit**

```bash
git add docs/data_sources.md docs/PROJECT_STATUS.md
git commit -m "docs: document the universe screening data pipeline"
```
