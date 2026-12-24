"""Parses one SEC Form 4 (insider transaction) XML document into plain dicts. Pure: no network calls.

Everything here is as reported in the filing except two fields we add: `category` (our grouping of the
SEC's transaction codes) and `value` (shares x price). A number the filing doesn't give is None, never 0.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from datetime import date

OPEN_MARKET_BUY = "open_market_buy"
OPEN_MARKET_SELL = "open_market_sell"
GRANT = "grant"
OPTION_EXERCISE = "option_exercise"
TAX_WITHHOLDING = "tax_withholding"
OTHER = "other"

# SEC transaction codes: https://www.sec.gov/edgar/searchedgar/ownershipformcodes.html
# P and S also cover private deals; the form does not say which, so neither can we.
CODES = {
    "P": (OPEN_MARKET_BUY, "open-market or private purchase"),
    "S": (OPEN_MARKET_SELL, "open-market or private sale"),
    "A": (GRANT, "grant or award from the company"),
    "M": (OPTION_EXERCISE, "exercise or conversion of an option or stock unit"),
    "X": (OPTION_EXERCISE, "exercise of an option"),
    "O": (OPTION_EXERCISE, "exercise of an out-of-the-money option"),
    "C": (OPTION_EXERCISE, "conversion of a derivative security"),
    "F": (TAX_WITHHOLDING, "shares withheld to pay tax or an exercise price"),
    "D": (OTHER, "returned to the company"),
    "E": (OTHER, "expiration of a short derivative position"),
    "G": (OTHER, "gift"),
    "H": (OTHER, "expiration or cancellation of a long derivative position"),
    "I": (OTHER, "discretionary transaction in a company plan"),
    "J": (OTHER, "other, explained in the filing"),
    "K": (OTHER, "equity swap or similar"),
    "L": (OTHER, "small acquisition"),
    "U": (OTHER, "tendered in a change of control"),
    "W": (OTHER, "inheritance"),
    "Z": (OTHER, "voting trust deposit or withdrawal"),
}
MAX_TEXT = 120


class Form4Error(ValueError):
    """The document isn't a Form 4 we can read, or isn't about the expected company."""


def parse(xml: bytes, issuer_cik: int) -> dict:
    """Returns {"insiders": [{"name", "role"}], "transactions": [...]}.

    `issuer_cik` guards against a filing where the company is the *owner*, reporting trades in some
    other company's stock: the SEC lists those under both companies.
    """
    # Real filings never declare a DTD. Refusing one rules out entity-expansion tricks.
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise Form4Error("unexpected DTD")
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, LookupError, ValueError) as e:
        raise Form4Error("not valid XML") from e
    if root.tag != "ownershipDocument":
        raise Form4Error("not an ownership document")
    cik = _text(root, "issuer/issuerCik") or ""
    if not cik.isdecimal() or int(cik) != issuer_cik:
        raise Form4Error("filing is about another company")

    insiders = [{"name": name, "role": _role(owner.find("reportingOwnerRelationship"))}
                for owner in root.iterfind("reportingOwner")
                if (name := _text(owner, "reportingOwnerId/rptOwnerName"))]
    if not insiders:
        raise Form4Error("no reporting owner")
    transactions = [_transaction(t, derivative=False)
                    for t in root.iterfind("nonDerivativeTable/nonDerivativeTransaction")]
    transactions += [_transaction(t, derivative=True)
                     for t in root.iterfind("derivativeTable/derivativeTransaction")]
    return {"insiders": insiders, "transactions": transactions}


def _transaction(node: ET.Element, derivative: bool) -> dict:
    code = _text(node, "transactionCoding/transactionCode")
    direction = {"A": "acquired", "D": "disposed"}.get(
        _text(node, "transactionAmounts/transactionAcquiredDisposedCode/value") or "")
    shares = _number(node, "transactionAmounts/transactionShares/value")
    price = _number(node, "transactionAmounts/transactionPricePerShare/value")
    return {
        "date": _date(node, "transactionDate/value"),
        "code": code,
        "code_meaning": CODES.get(code or "", (OTHER, None))[1],
        "category": _category(code, direction, derivative),
        "direction": direction,
        "security": _text(node, "securityTitle/value"),
        "derivative": derivative,
        "shares": shares,
        "price": price,
        "value": round(shares * price, 2) if shares and price else None,
        "shares_held_after": _number(node, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
        # Direct and indirect (trust, spouse, fund) stakes are counted separately in shares_held_after.
        "ownership": {"D": "direct", "I": "indirect"}.get(
            _text(node, "ownershipNature/directOrIndirectOwnership/value") or ""),
    }


def _category(code: str | None, direction: str | None, derivative: bool) -> str:
    category = CODES.get(code or "", (OTHER, None))[0]
    if category in (OPEN_MARKET_BUY, OPEN_MARKET_SELL):
        # Buying a put is a bet against the stock, so an option trade is never counted as a buy or sell of
        # shares. Nor is a row whose code and acquired/disposed flag contradict each other.
        expected = "acquired" if category == OPEN_MARKET_BUY else "disposed"
        if derivative or direction != expected:
            return OTHER
    return category


def _role(rel: ET.Element | None) -> str | None:
    if rel is None:
        return None

    def flag(tag: str) -> bool:
        return (_text(rel, tag) or "").lower() in ("1", "true")

    roles = []
    if flag("isOfficer"):
        roles.append(_text(rel, "officerTitle") or "Officer")
    if flag("isDirector"):
        roles.append("Director")
    if flag("isTenPercentOwner"):
        roles.append("10% owner")
    if flag("isOther"):
        roles.append(_text(rel, "otherText") or "Other")
    return ", ".join(roles) or None


def _text(node: ET.Element, path: str) -> str | None:
    return " ".join((node.findtext(path) or "").split())[:MAX_TEXT] or None


def _number(node: ET.Element, path: str) -> float | None:
    try:
        x = float(_text(node, path) or "")
    except ValueError:
        return None
    return x if math.isfinite(x) and x >= 0 else None


def _date(node: ET.Element, path: str) -> str | None:
    # Some filings append a timezone ("2026-11-19-05:00"), so only the first 10 characters are the date.
    try:
        return date.fromisoformat((_text(node, path) or "")[:10]).isoformat()
    except ValueError:
        return None
