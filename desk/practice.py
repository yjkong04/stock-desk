"""Practice rounds: guess what a hidden stock did next, using prices already stored on this Mac.

A round shows SHOWN sessions of a stock against SPY with the name and dates hidden, then asks whether the
stock beat SPY over the NEXT sessions that followed. Everything is real history; nothing is simulated.
Rounds never touch the paper portfolio or your points."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from desk import config, db
from desk import market_calendar as mc

SHOWN = 40
NEXT = 21  # about a month, the same length as the 1-month checkpoint
MAX_TRIES = 200


@dataclass(frozen=True)
class Round:
    ticker: str
    rows: list[dict]  # SHOWN + NEXT sessions of {"date", "stock", "spy"}, 100 on the last visible day

    @property
    def visible(self) -> list[dict]:
        return self.rows[:SHOWN]

    @property
    def stock_return(self) -> float:
        return self.rows[-1]["stock"] / 100 - 1

    @property
    def spy_return(self) -> float:
        return self.rows[-1]["spy"] / 100 - 1

    @property
    def beat_spy(self) -> bool:
        return self.stock_return > self.spy_return


def _closes(conn, ticker: str, today: date) -> dict[str, float]:
    return {r["date"]: r["close"] for r in db.recent_closes(conn, ticker, today, 5000)}


def candidates(conn) -> list[str]:
    """Stocks with enough stored closes for at least one round."""
    return [r["ticker"] for r in conn.execute(
        "SELECT ticker FROM prices WHERE ticker != ? GROUP BY ticker HAVING COUNT(*) >= ? ORDER BY ticker",
        (config.BENCHMARK, SHOWN + NEXT))]


def new_round(conn, today: date, rng: random.Random) -> Round | None:
    """A random stock and stretch of history, or None when there isn't enough stored yet."""
    tickers = candidates(conn)
    spy = _closes(conn, config.BENCHMARK, today)
    rng.shuffle(tickers)
    for ticker in tickers[:MAX_TRIES]:
        stock = _closes(conn, ticker, today)
        days = sorted(stock.keys() & spy.keys())
        starts = [i for i in range(len(days) - SHOWN - NEXT + 1) if _unbroken(days[i:i + SHOWN + NEXT])]
        if not starts:
            continue
        i = rng.choice(starts)
        window = days[i:i + SHOWN + NEXT]
        base = window[SHOWN - 1]
        return Round(ticker, [{"date": d, "stock": 100 * stock[d] / stock[base], "spy": 100 * spy[d] / spy[base]}
                              for d in window])
    return None


def _unbroken(days: list[str]) -> bool:
    """True when no trading session is missing, so 21 rows really are 21 sessions."""
    return len(mc.sessions(date.fromisoformat(days[0]), date.fromisoformat(days[-1]))) == len(days)
