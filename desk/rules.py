"""Hard portfolio rules. Enforced in code; the AI can't override them."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from desk import config

_EPS = 0.005  # dollars


@dataclass(frozen=True)
class PortfolioState:
    cash: float
    holdings_value: dict[str, float] = field(default_factory=dict)

    @property
    def portfolio_value(self) -> float:
        return self.cash + sum(self.holdings_value.values())


@dataclass(frozen=True)
class RuleResult:
    size_pct: float
    note: str | None = None


def apply_rules(action: str, ticker: str, size_pct: float, state: PortfolioState,
                max_position_pct: float = config.MAX_POSITION_PCT) -> RuleResult:
    if action not in ("buy", "sell") or not math.isfinite(size_pct) or size_pct <= 0:
        return RuleResult(0.0)
    pv = state.portfolio_value
    if not math.isfinite(pv) or pv <= 0:
        return RuleResult(0.0, "The portfolio has no value to trade with.")

    wanted = size_pct * pv
    held = state.holdings_value.get(ticker, 0.0)
    notes: list[str] = []

    if action == "buy":
        room = max(0.0, max_position_pct * pv - held)
        cash = max(0.0, state.cash)
        allowed = min(wanted, room, cash)
        if allowed < wanted - _EPS:
            if room <= cash:
                notes.append(f"Cut to stay under the {max_position_pct:.0%} position limit.")
            else:
                notes.append("Cut to the cash available (no borrowing).")
    else:
        if held <= 0:
            return RuleResult(0.0, f"Dropped: the portfolio holds no {ticker}, and short selling isn't allowed.")
        allowed = min(wanted, held)
        if allowed < wanted - _EPS:
            notes.append("Cut to the shares actually held.")

    if allowed <= _EPS:
        return RuleResult(0.0, notes[0] if notes else "Nothing left to trade after the rules.")
    return RuleResult(allowed / pv, " ".join(notes) or None)
