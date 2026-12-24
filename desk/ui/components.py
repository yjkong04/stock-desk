"""Formatting helpers and small HTML building blocks. Every dynamic string passes through esc()."""
from __future__ import annotations

import html
from datetime import date, datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import streamlit as st

from desk import config
from desk.ui.glossary import GLOSSARY

MINUS = "−"
_TZ = ZoneInfo(config.MARKET_TZ)


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _lines(s) -> list[str]:
    return ("" if s is None else str(s)).replace("\r\n", "\n").replace("\r", "\n").split("\n")


def esc_block(s) -> str:
    """esc() for multi-line text inside HTML: line breaks become <br>, because a blank line ends an HTML
    block and lets the rest render as Markdown (images, links)."""
    return "<br>".join(esc(line) for line in _lines(s))


def link(url: str, text: str) -> str:
    text = " ".join(_lines(text))
    if urlparse(url or "").scheme not in ("http", "https"):
        return esc(text)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'


def _neg(x: float, places: int) -> bool:
    """True when x is still negative after rounding to the displayed precision (no negative zero)."""
    return round(x, places) < 0


def fmt_money(x: float, cents: bool = True) -> str:
    places = 2 if cents or abs(x) < 10 else 0
    return f"{MINUS if _neg(x, places) else ''}${abs(x):,.{places}f}"


def fmt_signed_money(x: float) -> str:
    return f"{MINUS if _neg(x, 2) else '+'}${abs(x):,.2f}"


def fmt_pct(x: float) -> str:
    return f"{MINUS if _neg(x * 100, 2) else '+'}{abs(x) * 100:.2f}%"


def fmt_big_money(x: float) -> str:
    a = abs(x)
    if a >= 1e9:
        body = f"{a / 1e9:.1f}B"
    elif a >= 1e6:
        body = f"{a / 1e6:.0f}M"
    else:
        body = f"{a:,.0f}"
    return f"{MINUS if x < 0 else ''}${body}"


def fmt_date(d: date, today: date) -> str:
    return f"{d:%b} {d.day}" if d.year == today.year else f"{d:%b} {d.day}, {d.year}"


def fmt_time(dt: datetime) -> str:
    local = dt.astimezone(_TZ)
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d}{'am' if local.hour < 12 else 'pm'}"


def tone(x: float) -> str:
    return "gain" if x >= 0 else "loss"


_TONES = ("gain", "loss", "warn")
_LEVELS = ("gain", "warn", "loss", "muted")


def stat(label: str, value: str, sub: str | None = None, tone: str | None = None) -> str:
    cls = f"sd-sub sd-{tone}" if tone in _TONES else "sd-sub"
    sub_html = f'<p class="{cls}">{esc(sub)}</p>' if sub else ""
    return f'<p class="sd-label">{esc(label)}</p><p class="sd-hero">{esc(value)}</p>{sub_html}'


def status_dot(level: str, text: str) -> str:
    lvl = level if level in _LEVELS else "muted"
    return f'<p class="sd-status"><span class="sd-dot sd-dot-{lvl}"></span>{esc(text)}</p>'


def pill(text: str) -> str:
    return f'<span class="sd-pill">{esc(text)}</span>'


def tag(level: str, text: str) -> str:
    lvl = level if level in ("gain", "loss") else "muted"
    return f'<span class="sd-tag sd-tag-{lvl}">{esc(text)}</span>'


def fmt_points(n: int) -> str:
    return f"{MINUS if n < 0 else '+' if n > 0 else ''}{abs(n)}"


def matchup_legend(name: str, rows: list[dict], start: dict | None = None) -> str:
    """Chart legend with each line's change since `start` (default: the first row), so the lines are told apart by name and not only by color."""
    first, last = start or rows[0], rows[-1]
    return (f'<div class="sd-legend"><span><span class="sd-key sd-key-stock"></span>{esc(name)} '
            f'<b>{fmt_pct(last["stock"] / first["stock"] - 1)}</b></span>'
            f'<span><span class="sd-key sd-key-spy"></span>SPY <b>{fmt_pct(last["spy"] / first["spy"] - 1)}</b></span></div>')


def label_with_help(text: str, glossary_key: str) -> str:
    """A label with a native browser tooltip (the HTML `title` attribute) showing its
    glossary definition, so dashboard pages can stay readable to someone without a
    finance background without adding a visible caption to every metric.

    Falls back to a plain escaped label when `glossary_key` has no entry in
    desk/ui/glossary.py, rather than silently showing an empty tooltip."""
    definition = GLOSSARY.get(glossary_key)
    if not definition:
        return esc(text)
    return f'<span class="sd-help" title="{esc(definition)}">{esc(text)} <span class="sd-help-icon">ⓘ</span></span>'


def show(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def card(key: str):
    """A container styled as a card via its generated `st-key-card-<key>` class."""
    return st.container(key=f"card-{key}")


def panel(key: str):
    """A white panel on the coloured band, styled via its generated `st-key-panel-<key>` class."""
    return st.container(key=f"panel-{key}")
