"""Private view of real holdings.

Reads the newest Fidelity CSV on demand. Nothing is stored, logged, sent to the AI, or sent anywhere.
The account number column is never read into memory structures.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Kind = Literal["cash", "stock", "fund"]


class HoldingsError(ValueError):
    pass


@dataclass(frozen=True)
class Position:
    symbol: str
    description: str
    value: float
    kind: Kind


@dataclass(frozen=True)
class Holdings:
    source_name: str
    positions: tuple[Position, ...]

    @property
    def total(self) -> float:
        return sum(p.value for p in self.positions)

    def value_of(self, kind: Kind) -> float:
        return sum(p.value for p in self.positions if p.kind == kind)

    def share_of_top(self, n: int) -> float:
        invested = sorted((p.value for p in self.positions if p.kind != "cash"), reverse=True)
        return sum(invested[:n]) / self.total if self.total else 0.0


@dataclass(frozen=True)
class FeeFlag:
    symbol: str
    value: float
    expense_ratio_pct: float
    annual_cost: float


def parse_money(text: str | None) -> float | None:
    if text is None:
        return None
    t = text.strip().replace("$", "").replace(",", "").replace("+", "")
    if t in ("", "--"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def classify(symbol: str, description: str) -> Kind:
    if symbol.endswith("**") or "MONEY MARKET" in description.upper():
        return "cash"
    s = symbol.rstrip("*")
    if len(s) == 5 and s.endswith("X"):
        return "fund"
    return "stock"


def latest_csv(folder: Path) -> Path | None:
    folder = Path(folder)
    if not folder.is_dir():
        return None
    stamped = []
    for p in folder.glob("*.csv"):
        try:
            stamped.append((p.stat().st_mtime, p))
        except OSError:
            continue
    return max(stamped, key=lambda t: t[0])[1] if stamped else None


def _skip_symbol(symbol: str) -> bool:
    return not symbol or " " in symbol or symbol.lower() == "pending activity"


def _columns(fieldnames) -> dict[str, str]:
    """Normalized name (trimmed, casefolded) -> the header exactly as written in the file."""
    out: dict[str, str] = {}
    for name in fieldnames:
        if name is not None:
            out.setdefault(name.strip().casefold(), name)
    return out


def load(path: Path) -> Holdings:
    merged: dict[str, Position] = {}
    try:
        with Path(path).open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = _columns(reader.fieldnames or [])
            if "symbol" not in cols or "current value" not in cols:
                raise HoldingsError("This doesn't look like a Fidelity positions export (no Symbol or Current value column).")
            for row in reader:
                symbol = (row.get(cols["symbol"]) or "").strip()
                value = parse_money(row.get(cols["current value"]))
                if _skip_symbol(symbol) or value is None or value <= 0:
                    continue
                description = (row.get(cols["description"]) or "").strip() if "description" in cols else ""
                key = symbol.rstrip("*")
                if key in merged:
                    old = merged[key]
                    merged[key] = Position(key, old.description, old.value + value, old.kind)
                else:
                    merged[key] = Position(key, description, value, classify(symbol, description))
    except HoldingsError:
        raise
    except (UnicodeDecodeError, csv.Error, OSError) as e:
        raise HoldingsError(f"Couldn't read the Fidelity export ({type(e).__name__}).") from None
    if not merged:
        raise HoldingsError("No positions found in the export.")
    return Holdings(Path(path).name, tuple(merged.values()))


def _parse_ratio(text: str) -> float | None:
    try:
        v = float(text.strip().rstrip("%").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def load_expense_ratios(path: Path) -> dict[str, float]:
    path = Path(path)
    if not path.exists():
        return {}
    out: dict[str, float] = {}
    try:
        with path.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ticker = (r.get("ticker") or "").strip().upper()
                ratio = _parse_ratio(r.get("expense_ratio_pct") or "")
                if ticker and ratio is not None:
                    out[ticker] = ratio
    except (UnicodeDecodeError, csv.Error, OSError):
        return {}
    return out


def fee_flags(h: Holdings, ratios: dict[str, float], threshold_pct: float = 0.5) -> list[FeeFlag]:
    flags = [FeeFlag(p.symbol, p.value, ratios[p.symbol], p.value * ratios[p.symbol] / 100)
             for p in h.positions if p.symbol in ratios and ratios[p.symbol] >= threshold_pct]
    return sorted(flags, key=lambda f: -f.annual_cost)


def unknown_funds(h: Holdings, ratios: dict[str, float]) -> list[str]:
    return [p.symbol for p in h.positions if p.kind == "fund" and p.symbol not in ratios]
