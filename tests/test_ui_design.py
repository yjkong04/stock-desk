from datetime import date, datetime, timezone

import pandas as pd

from desk.ui import charts, components as c, theme

MINUS = "−"


def test_css_uses_every_token_and_no_placeholders_left():
    css = theme.css()
    for value in theme.TOKENS.values():
        assert value in css
    assert "$" not in css
    assert "st-key-card-" in css


def test_money_and_percent_formatting():
    assert c.fmt_money(12345.678) == "$12,345.68"
    assert c.fmt_money(-5.5) == f"{MINUS}$5.50"
    assert c.fmt_money(25000.4, cents=False) == "$25,000"
    assert c.fmt_money(7.25, cents=False) == "$7.25"
    assert c.fmt_signed_money(412.3) == "+$412.30"
    assert c.fmt_signed_money(-1) == f"{MINUS}$1.00"
    assert c.fmt_pct(0.0165) == "+1.65%"
    assert c.fmt_pct(-0.0042) == f"{MINUS}0.42%"
    assert c.fmt_big_money(1_234_000_000) == "$1.2B"
    assert c.fmt_big_money(-340_000_000) == f"{MINUS}$340M"
    assert c.fmt_big_money(12_500) == "$12,500"
    assert c.fmt_money(-0.004) == "$0.00"
    assert c.fmt_pct(-0.00001) == "+0.00%"
    assert c.fmt_signed_money(-0.004) == "+$0.00"


def test_dates_and_times():
    assert c.fmt_date(date(2026, 11, 25), date(2026, 11, 26)) == "Nov 25"
    assert c.fmt_date(date(2025, 11, 25), date(2026, 11, 26)) == "Nov 25, 2025"
    assert c.fmt_time(datetime(2026, 11, 25, 5, 14, tzinfo=timezone.utc)) == "12:14am"
    assert c.fmt_time(datetime(2026, 11, 25, 20, 5, tzinfo=timezone.utc)) == "3:05pm"


def test_escaping_and_safe_links():
    assert c.esc("<script>") == "&lt;script&gt;"
    assert c.link("javascript:alert(1)", "x") == "x"
    out = c.link("https://ok.example/a?b=1&c=2", "<b>claim</b>")
    assert 'href="https://ok.example/a?b=1&amp;c=2"' in out and "&lt;b&gt;" in out


def test_stat_and_status_markup():
    html = c.stat("Paper portfolio", "$25,000", "+$0.00 · +0.00% since start", "gain")
    assert 'class="sd-hero"' in html and "sd-gain" in html
    assert "sd-dot-loss" in c.status_dot("loss", "Missed")
    assert c.tone(-0.1) == "loss" and c.tone(0) == "gain"


def test_markup_escapes_and_whitelists_classes():
    html = c.stat("<i>", "<b>", "<u>", tone='gain" onmouseover="x')
    assert "<i>" not in html and "<b>" not in html and "<u>" not in html and "onmouseover" not in html
    dot = c.status_dot('bad" x="y', "<script>")
    assert "<script>" not in dot and "sd-dot-muted" in dot
    assert "&lt;b&gt;" in c.pill("<b>x</b>")


def test_filter_range_and_charts_build():
    df = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=100), "portfolio_value": range(100),
                       "spy_value": range(100)})
    assert len(charts.filter_range(df, "1W")) == 8
    assert len(charts.filter_range(df, "All")) == 100
    assert charts.equity_chart(df).to_dict()
    assert charts.price_chart(df.rename(columns={"portfolio_value": "close"})).to_dict()
    assert charts.sparkline(pd.DataFrame({"date": ["2026-01-01", "2026-01-02"], "close": [1, 2]}), up=True).to_dict()


def test_css_has_no_font_face_rules_for_unbundled_fonts():
    css = theme.css()
    assert "@font-face" not in css and "app/static/fonts" not in css
    assert theme.SERIF in css and theme.SANS in css
