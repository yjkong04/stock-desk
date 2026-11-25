"""Formatting helpers and small HTML building blocks. Every dynamic string passes through esc()."""
from __future__ import annotations

import html
from datetime import date, datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import streamlit as st

from desk import config

MINUS = "−"
_TZ = ZoneInfo(config.MARKET_TZ)


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def link(url: str, text: str) -> str:
    if urlparse(url or "").scheme not in ("http", "https"):
        return esc(text)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'


def _sign(x: float) -> str:
    return MINUS if x < 0 else ""


def fmt_money(x: float, cents: bool = True) -> str:
    body = f"{abs(x):,.2f}" if cents or abs(x) < 10 else f"{abs(x):,.0f}"
    return f"{_sign(x)}${body}"


def fmt_signed_money(x: float) -> str:
    return f"{'+' if x >= 0 else MINUS}${abs(x):,.2f}"


def fmt_pct(x: float) -> str:
    return f"{'+' if x >= 0 else MINUS}{abs(x) * 100:.2f}%"


def fmt_big_money(x: float) -> str:
    a = abs(x)
    if a >= 1e9:
        body = f"{a / 1e9:.1f}B"
    elif a >= 1e6:
        body = f"{a / 1e6:.0f}M"
    else:
        body = f"{a:,.0f}"
    return f"{_sign(x)}${body}"


def fmt_date(d: date, today: date) -> str:
    return f"{d:%b} {d.day}" if d.year == today.year else f"{d:%b} {d.day}, {d.year}"


def fmt_time(dt: datetime) -> str:
    local = dt.astimezone(_TZ)
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d}{'am' if local.hour < 12 else 'pm'}"


def tone(x: float) -> str:
    return "gain" if x >= 0 else "loss"


def stat(label: str, value: str, sub: str | None = None, tone: str | None = None) -> str:
    sub_html = f'<p class="sd-sub {"sd-" + tone if tone else ""}">{esc(sub)}</p>' if sub else ""
    return f'<p class="sd-label">{esc(label)}</p><p class="sd-hero">{esc(value)}</p>{sub_html}'


def status_dot(level: str, text: str) -> str:
    return f'<p class="sd-status"><span class="sd-dot sd-dot-{esc(level)}"></span>{esc(text)}</p>'


def pill(text: str) -> str:
    return f'<span class="sd-pill">{esc(text)}</span>'


def show(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def card(key: str):
    """A container styled as a card via its generated `st-key-card-<key>` class."""
    return st.container(key=f"card-{key}")
