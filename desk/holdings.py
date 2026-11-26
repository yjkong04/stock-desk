"""Private view of real holdings.

Reads the newest Fidelity CSV on demand. Nothing is stored, logged, sent to the AI, or sent anywhere.
The account number column is never read into memory structures.
"""
from __future__ import annotations

import csv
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
    files = sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def load(path: Path) -> Holdings:
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not {"Symbol", "Current value"} <= set(reader.fieldnames):
            raise HoldingsError("This doesn't look like a Fidelity positions export (no Symbol or Current value column).")
        positions = []
        for row in reader:
            symbol = (row.get("Symbol") or "").strip()
            value = parse_money(row.get("Current value"))
            if not symbol or value is None:
                continue
            description = (row.get("Description") or "").strip()
            positions.append(Position(symbol.rstrip("*"), description, value, classify(symbol, description)))
    if not positions:
        raise HoldingsError("No positions found in the export.")
    return Holdings(Path(path).name, tuple(positions))


def load_expense_ratios(path: Path) -> dict[str, float]:
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {r["ticker"].strip().upper(): float(r["expense_ratio_pct"])
                for r in csv.DictReader(f) if r.get("ticker") and r.get("expense_ratio_pct")}


def fee_flags(h: Holdings, ratios: dict[str, float], threshold_pct: float = 0.5) -> list[FeeFlag]:
    flags = [FeeFlag(p.symbol, p.value, ratios[p.symbol], p.value * ratios[p.symbol] / 100)
             for p in h.positions if p.symbol in ratios and ratios[p.symbol] >= threshold_pct]
    return sorted(flags, key=lambda f: -f.annual_cost)


def unknown_funds(h: Holdings, ratios: dict[str, float]) -> list[str]:
    return [p.symbol for p in h.positions if p.kind == "fund" and p.symbol not in ratios]
