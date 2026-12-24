"""The game layer: turns your approve/reject decisions into picks, points, streaks and a rank.

Nothing here is stored. Every number is derived from `proposals` and `outcomes`, the same rows the
Scorecard reads, so the game can never disagree with the real record.

How a pick is judged: each AI proposal is a claim that the stock will beat SPY (for a buy) or trail SPY
(for a sell). Approving says "yes, the claim holds"; rejecting says "no, it won't". At each checkpoint
(1 week, 1 month, 3 months) the measured outcome settles it.

Points are symmetric on purpose: a wrong pick costs exactly what a right one earns, and saying no scores
the same as saying yes. So picking more often, or trading more, isn't worth anything by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from desk import config, db, scorecard
from desk import market_calendar as mc

POINTS = {"1w": 10, "1m": 20, "3m": 30}
HORIZON_LABELS = {"1w": "1 week", "1m": "1 month", "3m": "3 months"}
RANKS = [(0, "Rookie"), (50, "Scout"), (150, "Analyst"), (300, "Strategist"), (600, "Portfolio manager")]
MIN_RECORD = 10  # below this many settled calls, a hit rate says almost nothing, so none is shown


@dataclass(frozen=True)
class Rank:
    name: str
    floor: int
    next_name: str | None
    next_at: int | None


@dataclass(frozen=True)
class Record:
    """How often past AI calls at one confidence level turned out right."""
    right: int
    total: int

    @property
    def rate(self) -> float | None:
        return self.right / self.total if self.total >= MIN_RECORD else None


@dataclass(frozen=True)
class Checkpoint:
    horizon: str
    settles_on: date
    points: int


def rank_for(points: int) -> Rank:
    """Negative totals stay at the first rank; ranks only describe the current total."""
    i = max((n for n, (floor, _) in enumerate(RANKS) if points >= floor), default=0)
    floor, name = RANKS[i]
    following = RANKS[i + 1] if i + 1 < len(RANKS) else None
    return Rank(name, floor, following[1] if following else None, following[0] if following else None)


def checkpoints(as_of: date) -> list[Checkpoint]:
    """When a call made on data through `as_of` gets settled. Same clock as scorecard.update_outcomes."""
    entry = mc.next_trading_day(as_of)
    return [Checkpoint(h, mc.add_trading_days(entry, n), POINTS[h]) for h, n in config.HORIZONS.items()]


def settled_picks(conn) -> pd.DataFrame:
    """One row per (pick, checkpoint) already measured, newest last. Calls you let expire aren't picks.

    Columns: proposal_id, ticker, action, horizon, measured_on, excess (the call's edge over SPY, positive
    when the AI was right), backed (you approved it), correct, points."""
    df = scorecard.outcome_frame(conn)
    df = df[df["status"].isin((*scorecard.APPROVED, "rejected"))].copy()
    measured = {(r["proposal_id"], r["horizon"]): r["measured_on"]
                for r in conn.execute("SELECT proposal_id, horizon, measured_on FROM outcomes")}
    df["measured_on"] = [measured[key] for key in zip(df["proposal_id"], df["horizon"])]
    df["backed"] = df["status"] != "rejected"
    df["correct"] = (df["excess"] > 0) == df["backed"]
    df["points"] = [POINTS[h] if ok else -POINTS[h] for h, ok in zip(df["horizon"], df["correct"])]
    columns = ["proposal_id", "ticker", "action", "horizon", "measured_on", "excess", "backed", "correct", "points"]
    return df[columns].sort_values(["measured_on", "proposal_id"]).reset_index(drop=True)


def streaks(picks: pd.DataFrame) -> tuple[int, int]:
    """(current, best) run of right picks, counted at the 1-week checkpoint so each pick counts once."""
    current = best = 0
    for ok in picks[picks["horizon"] == "1w"]["correct"]:
        current = current + 1 if ok else 0
        best = max(best, current)
    return current, best


def leaderboard(picks: pd.DataFrame) -> list[dict]:
    """You against simple rivals judged on exactly the same calls, highest points first.

    Backing every call shows whether your filtering adds anything to the AI. Passing on every call is its
    mirror image. A coin flip averages zero, because right and wrong are worth the same."""
    if picks.empty:
        return []
    ai_right = picks["excess"] > 0
    worth = picks["horizon"].map(POINTS)

    def entry(name: str, right: pd.Series) -> dict:
        return {"name": name, "points": int(worth.where(right, -worth).sum()), "accuracy": float(right.mean())}

    rows = [entry("You", picks["correct"].astype(bool)), entry("Backs every AI call", ai_right),
            entry("Passes on every AI call", ~ai_right),
            {"name": "Coin flip, on average", "points": 0, "accuracy": 0.5}]
    return sorted(rows, key=lambda r: (-r["points"], r["name"] != "You"))


def points_over_time(picks: pd.DataFrame) -> pd.DataFrame:
    """Your running total beside the total for backing every AI call, one row per day with a result."""
    worth = picks["horizon"].map(POINTS)
    daily = pd.DataFrame({"date": picks["measured_on"], "You": picks["points"],
                          "Backs every AI call": worth.where(picks["excess"] > 0, -worth)})
    return daily.groupby("date").sum().cumsum().reset_index()


def ai_record(outcomes: pd.DataFrame, confidence: str, horizon: str = "1w") -> Record:
    """The AI's past calls at this confidence, including ones you rejected or let expire."""
    d = outcomes[(outcomes["horizon"] == horizon) & (outcomes["confidence"] == confidence)]
    return Record(int((d["excess"] > 0).sum()), len(d))


def open_picks(conn, today: date) -> list[dict]:
    """Decided calls with at least one checkpoint left, newest first, with where they stand right now."""
    done: dict[int, set[str]] = {}
    for r in conn.execute("SELECT proposal_id, horizon FROM outcomes"):
        done.setdefault(r["proposal_id"], set()).add(r["horizon"])
    out = []
    for p in conn.execute("SELECT id, ticker, action, status, as_of_date FROM proposals "
                          "WHERE status NOT IN ('pending', 'expired') ORDER BY id DESC").fetchall():
        as_of = date.fromisoformat(p["as_of_date"])
        left = [c for c in checkpoints(as_of) if c.horizon not in done.get(p["id"], set())]
        if not left:
            continue
        edge = scorecard.running_edge(conn, p["ticker"], p["action"], as_of, today)
        backed = p["status"] != "rejected"
        out.append({"id": p["id"], "ticker": p["ticker"], "action": p["action"], "status": p["status"],
                    "backed": backed, "next": left[0], "edge": edge,
                    "winning": None if edge is None else (edge > 0) == backed})
    return out


def matchup(conn, ticker: str, today: date, n: int = 60) -> list[dict]:
    """The stock and SPY over the same recent sessions, both starting at 100. Empty if either is missing."""
    stock = {r["date"]: r["close"] for r in db.recent_closes(conn, ticker, today, n)}
    spy = {r["date"]: r["close"] for r in db.recent_closes(conn, config.BENCHMARK, today, n)}
    days = sorted(stock.keys() & spy.keys())
    if len(days) < 2:
        return []
    return [{"date": d, "stock": 100 * stock[d] / stock[days[0]], "spy": 100 * spy[d] / spy[days[0]]} for d in days]
