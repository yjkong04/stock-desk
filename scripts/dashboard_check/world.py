"""The made-up market, trades and holdings that the dashboard is checked against.

Every expected number here is worked out from the raw inputs WITHOUT importing `desk`. If the
expectations came from the app's own code, a bug there would change both sides and go unnoticed.

Prices move in straight lines so that a person can check any figure by hand. No company, price or
holding here is real.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone

import pandas_market_calendars as mcal

DAYS = 130                 # trading sessions of history; the last one is index 129
LAST = DAYS - 1
START_CAPITAL = 25_000.0
SLIPPAGE = 0.0005          # README: fills cost 0.05%
SPLIT_DAY, SPLIT_RATIO = 115, 2.0   # CHRL splits 2-for-1
MARK_FROM = 99             # the first night the paper portfolio was valued
HORIZONS = {"1w": 5, "1m": 21, "3m": 63}
ACCOUNT_NUMBER = "Z99-CANARY-0001"  # in the fake Fidelity export; must never appear on screen


@dataclass(frozen=True)
class Proposal:
    ticker: str
    action: str
    size_pct: float
    as_of: int                # session index
    confidence: str
    outcome: str              # approved | rejected | expired | pending
    thesis: str = "Made-up thesis for checking the dashboard."
    note: str | None = None
    late: bool = False
    incomplete: bool = False
    rule_note: str | None = None


PROPOSALS = [
    Proposal("BRVO", "buy", 0.05, 40, "low", "rejected", note="Too risky for me"),
    Proposal("ALFA", "buy", 0.10, 90, "low", "expired"),
    Proposal("ALFA", "buy", 0.15, 99, "high", "approved"),
    Proposal("BRVO", "buy", 0.10, 99, "medium", "approved"),
    Proposal("CHRL", "buy", 0.10, 109, "high", "approved"),
    Proposal("BRVO", "sell", 0.04, 119, "medium", "approved"),
    Proposal("ALFA", "sell", 0.05, 129, "medium", "pending",
             thesis="Margins <b>peaked</b> last quarter.\n\n![x](https://example.com/x.png) Growth is slowing."),
    Proposal("NEWX", "buy", 0.08, 129, "low", "pending", late=True, incomplete=True,
             rule_note="Cut to stay under the 20% position limit."),
]


def close(ticker: str, i: int) -> float:
    """The price as it traded that day (CHRL drops from 200 to 100 on its split day)."""
    after = max(0, i - 99)
    if ticker == "SPY":
        return 400.0 + after
    if ticker == "ALFA":     # climbs to 120, dips to 116, recovers to 122
        return 100.0 + (after if i <= 119 else 20 - (i - 119) if i <= 123 else 16 + (i - 123))
    if ticker == "BRVO":     # falls steadily from 50 to 35
        return 50.0 - 0.5 * after
    if ticker == "CHRL":
        return 200.0 if i < SPLIT_DAY else 100.0 + max(0, i - 119)
    raise KeyError(ticker)


def open_(ticker: str, i: int) -> float:
    """Each day opens at the previous close, in that day's shares."""
    if i == 0:
        return close(ticker, 0)
    previous = close(ticker, i - 1)
    return previous / SPLIT_RATIO if ticker == "CHRL" and i == SPLIT_DAY else previous


def dividend_adjusted(ticker: str, i: int) -> float:
    """ALFA paid a 2% dividend on day 60, so earlier prices are 2% lower once adjusted."""
    price = close(ticker, i)
    if ticker == "CHRL" and i < SPLIT_DAY:
        price /= SPLIT_RATIO
    return price * (0.98 if ticker == "ALFA" and i < 60 else 1.0)


def trading_days(now: datetime) -> list[date]:
    """The last DAYS sessions that have closed."""
    schedule = mcal.get_calendar("NYSE").schedule(start_date="2020-01-01", end_date=now.date())
    done = schedule[schedule["market_close"] <= now]
    return [ts.date() for ts in done.index[-DAYS:]]


# --- the ledger, worked out by hand -----------------------------------------
def simulate() -> dict:
    cash = START_CAPITAL
    shares: dict[str, float] = {}
    cost: dict[str, float] = {}
    fills, equity = [], []
    for i in range(MARK_FROM, DAYS):
        if i == SPLIT_DAY and "CHRL" in shares:
            shares["CHRL"] *= SPLIT_RATIO
        for p in PROPOSALS:
            if p.outcome != "approved" or p.as_of + 1 != i:
                continue
            price = open_(p.ticker, i)
            value = cash + sum(n * open_(t, i) for t, n in shares.items())
            dollars = p.size_pct * value
            held = shares.get(p.ticker, 0.0)
            if p.action == "buy":
                paid = price * (1 + SLIPPAGE)
                n = math.floor(dollars / paid * 1e6) / 1e6
                cash -= n * paid
                shares[p.ticker] = held + n
                cost[p.ticker] = cost.get(p.ticker, 0.0) + n * paid
            else:
                paid = price * (1 - SLIPPAGE)
                n = min(dollars / price, held)
                cash += n * paid
                shares[p.ticker] = held - n
                cost[p.ticker] *= (held - n) / held
            fills.append({"day": i, "ticker": p.ticker, "side": p.action, "shares": n, "price": paid})
        value = cash + sum(n * close(t, i) for t, n in shares.items())
        equity.append({"day": i, "value": value, "cash": cash, "spy": START_CAPITAL * close("SPY", i) / 400.0})
    return {"cash": cash, "shares": shares, "cost": cost, "fills": fills, "equity": equity}


def outcomes() -> list[dict]:
    """How each call did against SPY, from the next open to the close n sessions later."""
    out = []
    for p in PROPOSALS:
        entry = p.as_of + 1
        for horizon, n in HORIZONS.items():
            target = entry + n
            if target > LAST:
                continue
            factor = SPLIT_RATIO if p.ticker == "CHRL" and entry < SPLIT_DAY <= target else 1.0
            stock = close(p.ticker, target) * factor / open_(p.ticker, entry) - 1
            spy = close("SPY", target) / open_("SPY", entry) - 1
            out.append({"horizon": horizon, "outcome": p.outcome, "confidence": p.confidence,
                        "excess": (stock - spy) * (1 if p.action == "buy" else -1)})
    return out


def game_points() -> tuple[int, float]:
    """(points, share right). Approving wins if the call beat SPY, rejecting wins if it didn't."""
    worth = {"1w": 10, "1m": 20, "3m": 30}
    picks = [(worth[o["horizon"]], (o["excess"] > 0) == (o["outcome"] == "approved"))
             for o in outcomes() if o["outcome"] in ("approved", "rejected")]
    return sum(n if ok else -n for n, ok in picks), sum(ok for _, ok in picks) / len(picks)


# --- other fixtures ------------------------------------------------------------
HOLDINGS = [  # symbol, description, value; $20,000 in total
    ("ALFA", "ALFA INDUSTRIES INC", 6000.0),
    ("HIFEX", "HIGH FEE EXAMPLE FUND", 8000.0),
    ("BRVO", "BRAVO STORES CORP", 2000.0),
    ("LOWEX", "LOW FEE INDEX FUND", 1500.0),
    ("CHRL", "CHARLIE CHIPS INC", 900.0),
    ("DLTA", "DELTA WORKS INC", 400.0),
    ("SPAXX**", "HELD IN MONEY MARKET", 1200.0),
]
EXPENSE_RATIOS = {"HIFEX": 0.85, "LOWEX": 0.03}

COMPANIES = {  # ticker -> (name, sector, market cap)
    "ALFA": ("Alfa Industries Inc", "Industrials", 12_000_000_000),
    "BRVO": ("Bravo Stores Corp", "Consumer Cyclical", 3_000_000_000),
    "CHRL": ("Charlie Chips Inc", "Technology", 45_000_000_000),
    "NEWX": ("Newx Labs Inc", "Healthcare", None),
    "ECHO": ("Echo Energy Inc", "Energy", None),
}

# ALFA's last five quarters, oldest first, in millions of dollars.
QUARTERS = {
    "Revenues": [800, 850, 900, 950, 1000],
    "NetIncomeLoss": [100, 110, 120, 130, 150],
    "NetCashProvidedByUsedInOperatingActivities": [160, 170, 180, 190, 200],
    "CashAndCashEquivalentsAtCarryingValue": [250, 260, 270, 280, 300],
    "LongTermDebt": [240, 230, 220, 210, 200],
    "Assets": [1800, 1850, 1900, 1950, 2000],
    "Liabilities": [880, 885, 890, 895, 900],
    "StockholdersEquity": [920, 965, 1010, 1055, 1100],
    "PaymentsToAcquirePropertyPlantAndEquipment": [40, 42, 44, 46, 50],
}

SCREEN = {  # ECHO has no market cap or revenue growth: missing, not zero
    "ALFA": {"market_cap": 12e9, "revenue_yoy_growth": 0.25, "net_margin": 0.15},
    "BRVO": {"market_cap": 3e9, "revenue_yoy_growth": -0.10, "net_margin": 0.02},
    "CHRL": {"market_cap": 45e9, "revenue_yoy_growth": 0.40, "net_margin": 0.30},
    "ECHO": {"net_margin": -0.05},
}

DIGEST = "ALFA kept climbing overnight.\n\nBRVO <i>fell again</i> after a weak sales update."


def quarter_ends(last_day: date) -> list[date]:
    """The five quarter ends already reported by `last_day`, allowing 45 days for filing."""
    ends = [date(y, m, d) for y in range(last_day.year - 2, last_day.year + 1)
            for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))]
    return [e for e in ends if (last_day - e).days >= 45][-5:]


# --- expectations, as they should be shown -------------------------------------
def money(x: float, cents: bool = True) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.{2 if cents else 0}f}"


def pct(x: float) -> str:
    return f"{x * 100:+.2f}%"


def expected() -> dict[str, dict[str, str]]:
    """Section -> {what it is: the text that must be on screen}."""
    ledger = simulate()
    final = ledger["equity"][-1]
    ret, spy = final["value"] / START_CAPITAL - 1, final["spy"] / START_CAPITAL - 1
    peak, worst = 0.0, 0.0
    for row in ledger["equity"]:
        peak = max(peak, row["value"])
        worst = min(worst, row["value"] / peak - 1)
    portfolio = {
        "Portfolio value": money(final["value"], cents=False),
        "Gain since start": f"{final['value'] - START_CAPITAL:+,.2f}".replace("+", "+$").replace("-", "-$"),
        "Return since start": pct(ret),
        "Return compared with SPY": pct(ret - spy),
        "SPY return": f"SPY: {pct(spy)}",
        "Worst drop from a peak": pct(worst),
        "Cash": money(ledger["cash"]),
        "Cash share": f"{ledger['cash'] / final['value']:.1%}",
    }
    for t, n in ledger["shares"].items():
        portfolio[f"{t} average cost"] = money(ledger["cost"][t] / n)
        portfolio[f"{t} last close"] = money(close(t, LAST))
        portfolio[f"{t} value"] = money(n * close(t, LAST))
        portfolio[f"{t} share of portfolio"] = f"{n * close(t, LAST) / final['value']:.1%}"
    for f in ledger["fills"]:
        portfolio[f"{f['ticker']} {f['side']} price on day {f['day']}"] = money(f["price"])

    ma50 = sum(close("ALFA", i) for i in range(LAST - 49, DAYS)) / 50
    alfa_total = close("ALFA", LAST) / dividend_adjusted("ALFA", 0) - 1
    spy_total = close("SPY", LAST) / close("SPY", 0) - 1
    points, right = game_points()
    market_cap = COMPANIES["ALFA"][2] or 0
    free_cash = (sum(QUARTERS["NetCashProvidedByUsedInOperatingActivities"][-4:])
                 - sum(QUARTERS["PaymentsToAcquirePropertyPlantAndEquipment"][-4:]))
    total = sum(v for _, _, v in HOLDINGS)
    held = sorted((v for s, _, v in HOLDINGS if not s.endswith("**")), reverse=True)
    return {
        "Play": {
            "SPY's last session": pct(close("SPY", LAST) / close("SPY", LAST - 1) - 1),
            "10-year yield": "4.25%",
            "Run finish time": "12:12am",
            "Digest text": "ALFA kept climbing overnight.",
            "HTML in the digest shown as plain text": "BRVO <i>fell again</i>",
            "Your points": f"{points:+d} pts",
            "Picks right": f"{right:.0%}",
            "Portfolio compared with SPY": pct(ret - spy),
            "Sell call": "Sell 5%, medium confidence",
            "Buy call": "Buy 8%, low confidence",
            "Risk beside the call": "A made-up risk",
            "Incomplete-data warning": "Incomplete data",
            "Late warning": "Late call",
        },
        "Portfolio": portfolio,
        "Watchlist": {
            "ALFA last close": money(close("ALFA", LAST)),
            "ALFA change over 30 sessions": pct(close("ALFA", LAST) / close("ALFA", LAST - 29) - 1),
            "BRVO change over 30 sessions": pct(close("BRVO", LAST) / close("BRVO", LAST - 29) - 1),
            "CHRL change over 30 sessions, allowing for the split":
                pct(close("CHRL", LAST) / (close("CHRL", LAST - 29) / SPLIT_RATIO) - 1),
            "NEWX has no prices": "No prices yet",
            "Insider trade": "bought 1,500 of Common Stock at $118.00 ($177,000 total)",
            "What the AI said": "ALFA is growing steadily.",
        },
        "Research": {
            "Company name": "Alfa Industries Inc",
            "Market cap": "$12.0B",
            "Total return, with dividends": pct(alfa_total),
            "Largest drop": pct(close("ALFA", 123) / close("ALFA", 119) - 1),
            "Return compared with SPY": pct(alfa_total - spy_total),
            "50-day average": money(ma50),
            "200-day average is unavailable": "not enough history yet",
            "Latest revenue": "$1.0B",
            "Revenue growth over a year": "+25.00%",
            "Net income growth over a year": "+50.00%",
            "Net margin": "+15.00%",
            "Operating cash flow margin": "+20.00%",
            "Cash to debt": "1.50x",
            "Liabilities to assets": "+45.00%",
            "Price to sales, on 12 months": f"{market_cap / (sum(QUARTERS['Revenues'][-4:]) * 1e6):.2f}x",
            "Price to earnings, on 12 months": f"{market_cap / (sum(QUARTERS['NetIncomeLoss'][-4:]) * 1e6):.2f}x",
            "Price to free cash flow, on 12 months": f"{market_cap / (free_cash * 1e6):.2f}x",
        },
        "Screening": {
            "Number of results": "4 of 4 candidates",
            "ALFA market cap": "$12.0B",
            "BRVO revenue growth": "-10.00%",
            "CHRL net margin": "30.00%",
        },
        "Holdings": {
            "Total": money(total, cents=False),
            "Cash share": f"{1200 / total:.0%}",
            "Top 5 share": f"{sum(held[:5]) / total:.0%}",
            "High-fee fund's yearly cost": "about $68 a year",
            "Largest position's share": f"{8000 / total:.0%}",
        },
        "Run log": {
            "Failed run's error": "Connection dropped (made up)",
            "Partial run": "Partial",
        },
    }


def expected_shares() -> dict[str, float]:
    return simulate()["shares"]


def expected_scorecard(horizon: str = "1m") -> dict[str, tuple[int, str, str]]:
    """Group -> (calls, average vs SPY, share that beat SPY)."""
    rows = [o for o in outcomes() if o["horizon"] == horizon]
    groups = {
        "All AI calls": rows,
        "Calls you approved": [o for o in rows if o["outcome"] == "approved"],
        "Calls you rejected": [o for o in rows if o["outcome"] == "rejected"],
        "Calls left to expire": [o for o in rows if o["outcome"] == "expired"],
    }
    table = {}
    for name, group in groups.items():
        if not group:
            table[name] = (0, "-", "-")
            continue
        excess = [o["excess"] for o in group]
        table[name] = (len(group), pct(sum(excess) / len(excess)),
                       f"{sum(e > 0 for e in excess) / len(excess):.0%}")
    return table


def as_json(now: datetime | None = None) -> dict:
    """Everything the seeding script and the offline data feeds need, as plain data."""
    days = trading_days(now or datetime.now(timezone.utc))
    prices = {t: [{"date": days[i].isoformat(), "open": open_(t, i), "close": close(t, i),
                   "adj_close": dividend_adjusted(t, i)} for i in range(DAYS)]
              for t in ("SPY", "ALFA", "BRVO", "CHRL")}
    return {
        "days": [d.isoformat() for d in days], "mark_from": MARK_FROM, "prices": prices,
        "split": {"ticker": "CHRL", "day": days[SPLIT_DAY].isoformat(), "ratio": SPLIT_RATIO},
        "start_capital": START_CAPITAL, "proposals": [asdict(p) for p in PROPOSALS],
        "companies": {t: {"name": n, "sector": s, "market_cap": m} for t, (n, s, m) in COMPANIES.items()},
        "quarter_ends": [d.isoformat() for d in quarter_ends(days[-1])], "quarters": QUARTERS,
        "screen": SCREEN, "digest": DIGEST, "holdings": HOLDINGS, "expense_ratios": EXPENSE_RATIOS,
        "account_number": ACCOUNT_NUMBER,
    }


def facts_markdown() -> str:
    """The answer sheet a verifier reads: raw inputs first, then what should be on screen."""
    ledger = simulate()
    lines = [
        "# What the made-up data says", "",
        "Worked out without the app's code. If the screen disagrees, suspect the app first, then this sheet.", "",
        "## Raw inputs", "",
        f"- {DAYS} trading sessions, numbered 0 to {LAST}. Each day opens at the previous close.",
        "- SPY: $400 until session 99, then +$1 a session, ending at $430.",
        "- ALFA: $100 until session 99, up to $120 at 119, down to $116 at 123, up to $122 at 129. "
        "Paid a 2% dividend on session 60.",
        "- BRVO: $50 until session 99, then -$0.50 a session, ending at $35.",
        "- CHRL: $200 until a 2-for-1 split on session 115, then $100, and from 120 +$1 a session, ending at $110.",
        "- NEWX: on the watchlist, with no prices at all.",
        f"- Paper portfolio: starts with $25,000 on session 99. Fills cost {SLIPPAGE:.2%}.",
        "", "| # | Call | Size | Decided after session | Confidence | Outcome |", "|---|---|---|---|---|---|",
        *[f"| {n} | {p.action} {p.ticker} | {p.size_pct:.0%} | {p.as_of} | {p.confidence} | {p.outcome} |"
          for n, p in enumerate(PROPOSALS, 1)],
        "", "Fills (at the next session's open, plus or minus the cost):", "",
        *[f"- Session {f['day']}: {f['side']} {f['shares']:.4f} {f['ticker']} at {money(f['price'])}"
          for f in ledger["fills"]],
        "", "ALFA's last five quarters, in millions, oldest first:", "",
        *[f"- {tag}: {values}" for tag, values in QUARTERS.items()],
        "", f"Screening candidates (a missing figure is missing, not zero): `{SCREEN}`",
        "", f"Fidelity export: `{HOLDINGS}`; yearly fees in %: `{EXPENSE_RATIOS}`. "
        f"The account number {ACCOUNT_NUMBER} must never be shown.",
        "", "## What should be on screen",
    ]
    for section, items in expected().items():
        lines += ["", f"### {section}", "", *[f"- {what}: `{text}`" for what, text in items.items()]]
    lines += ["", "Shares held: " + ", ".join(f"{t} {n:.4f}" for t, n in expected_shares().items())]
    for horizon in HORIZONS:
        lines += ["", f"### Scorecard, {horizon}", ""]
        lines += [f"- {g}: {n} calls, average {avg}, beat SPY {beat}"
                  for g, (n, avg, beat) in expected_scorecard(horizon).items()]
    return "\n".join(lines) + "\n"
