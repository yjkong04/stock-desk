import re
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from desk import scoring, valuation
from desk.ui import charts, components as c, theme
from desk.ui.glossary import GLOSSARY
from desk.ui.pages import scorecard_page
from desk.ui.pages.watchlist_page import LABELS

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
    assert c.fmt_pct(0.8427, change=False) == "84.27%"
    assert c.fmt_pct(-0.05, change=False) == f"{MINUS}5.00%"


def test_the_same_price_is_rounded_the_same_way_after_arithmetic():
    """An average cost is a division, which can leave a tiny error on an exact half cent."""
    assert c.fmt_money(50.02500000000001) == c.fmt_money(50.025)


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


def test_css_only_loads_fonts_that_are_bundled():
    css = theme.css()
    urls = re.findall(r'url\("([^"]+)"\)', css)
    assert urls == [f"/app/static/fonts/{theme.FONT_FILE}"]
    fonts = Path(theme.__file__).resolve().parents[2] / "static" / "fonts"
    assert (fonts / theme.FONT_FILE).is_file() and (fonts / "archivo-OFL.txt").is_file()


def test_leaderboard_ranks_each_column_on_its_own_and_marks_you():
    rows = [{"name": "You", "points": 0, "accuracy": .6}, {"name": "Coin flip, on average", "points": 0, "accuracy": .5},
            {"name": "Backs every AI call", "points": 40, "accuracy": .4}]
    by_points = scorecard_page.ranking_html(rows, "points", c.fmt_points)
    assert by_points.index("Backs every") < by_points.index("sd-place-you") < by_points.index("Coin flip")
    by_rate = scorecard_page.ranking_html(rows, "accuracy", "{:.0%}".format)
    assert by_rate.index("sd-place-you") < by_rate.index("Backs every")


def test_a_group_without_results_shows_no_rate():
    assert "%" not in scorecard_page.option_html("Low confidence", 0, float("nan"), float("nan"))
    assert "width:25%" in scorecard_page.option_html("High confidence", 4, .25, -.01)


def _spark_df():
    return pd.DataFrame({"date": [f"2026-10-{i + 1:02d}" for i in range(30)],
                         "close": [340 + (i % 8) * 2.0 + i * 0.3 for i in range(30)]})


def test_sparkline_spec_shows_shape():
    df = _spark_df()
    assert df["close"].max() > df["close"].min()
    spec = charts.sparkline(df, up=True).to_dict()
    y = spec["encoding"]["y"]
    assert y["field"] == "close" and y["scale"]["zero"] is False and y["scale"]["nice"] is False
    assert (spec["width"], spec["height"]) == (120, 32)
    assert spec["autosize"]["type"] == "pad"
    ds = next(iter(spec["datasets"].values()))
    closes = [r["close"] for r in ds]
    assert len(closes) == 30 and max(closes) > min(closes)


def test_label_with_help_adds_tooltip_for_known_key():
    html = c.label_with_help("Net margin", "net_margin")
    assert 'title="' in html and GLOSSARY["net_margin"] in html
    assert "Net margin" in html and "sd-help-icon" in html


def test_label_with_help_falls_back_to_plain_label_for_unknown_key():
    html = c.label_with_help("<script>Mystery metric</script>", "no_such_key")
    assert html == c.esc("<script>Mystery metric</script>")
    assert "title=" not in html


def test_glossary_covers_every_metric_key_shown_on_the_dashboard():
    # Fundamentals rows (watchlist_page.LABELS), scoring categories/metrics, and the
    # valuation/growth ratio keys computed by desk/valuation.py all get rendered through
    # label_with_help() -- every key those modules can produce must have a glossary
    # entry, or a dashboard page would silently show a plain label with no explanation.
    growth_output_keys = {f"{key}_yoy_growth" for key in valuation._GROWTH_METRICS}
    required_keys = (set(LABELS)                                  # fundamentals rows
                     | set(scoring.CATEGORY_METRICS)                # score category titles
                     | {key for keys in scoring.CATEGORY_METRICS.values() for key in keys}  # score metrics
                     | growth_output_keys                           # compute_growth_rates() output keys
                     | {"price_to_sales", "net_margin", "operating_cash_flow_margin",
                        "cash_to_debt", "liabilities_to_assets"}     # compute_ratios() output keys
                     | set(valuation.missing_ratio_reasons())       # "why isn't P/E shown" expander
                     | {"total_return", "max_drawdown", "volatility", "relative_return",
                        "moving_average", "brier_score", "beat_spy", "avg_vs_spy"})  # free-text keys
    uncovered = required_keys - set(GLOSSARY)
    assert not uncovered, f"desk/ui/glossary.py is missing entries for: {sorted(uncovered)}"


def test_typography_rules_beat_streamlit_markdown_defaults():
    css = theme.css()
    for cls, size in (("sd-hero", "40px"), ("sd-card-title", "18px"), ("sd-label", "13px")):
        rule = css[css.index(f'p.{cls} {{'):].split("}")[0]
        assert size in rule and "!important" in rule
        assert css.count(f'[data-testid="stMarkdownContainer"] p.{cls}') == 1
    assert '[data-testid="stMarkdownContainer"] .sd-body { font-size: 15px !important' in css


def test_practice_chart_carries_no_dates_before_the_guess():
    rows = [{"date": f"2026-10-{i:02d}", "stock": 100 + i, "spy": 100} for i in range(1, 11)]
    assert "2026-10" not in str(charts.matchup_chart(rows, "Mystery stock", show_dates=False).to_dict())
    assert "2026-10" in str(charts.matchup_chart(rows, "AAA", decided_on="2026-10-05").to_dict())


def test_a_one_week_chart_labels_each_day_once():
    df = pd.DataFrame({"date": pd.date_range("2026-12-16", periods=6), "portfolio_value": range(6), "spy_value": range(6)})
    ticks = charts.equity_chart(df).to_dict()["layer"][0]["encoding"]["x"]["axis"]["values"]
    assert [t["date"] for t in ticks] == [16, 17, 18, 19, 20, 21]


@pytest.mark.parametrize("values, decimals, letter", [
    ([1.8e9, 1.85e9, 2.0e9], 2, "B"), ([880e6, 900e6], 0, "M"), ([170e6, 172e6], 1, "M"),
    ([-3e9, 5e9], 0, "B"), ([5e8, 5e8], 2, "M"), ([1.0, 9.0], 0, "")])
def test_trend_axis_labels_have_enough_decimals_to_differ(values, decimals, letter):
    label = charts._dollar_label(pd.Series(values))
    assert f"$,.{decimals}f" in label and label.endswith(f"'{letter}'")


def test_trend_chart_labels_each_period_once():
    df = pd.DataFrame({"period_end": ["2026-06-30", "2026-09-30"], "value": [3.6e9, 3.7e9], "form": "10-Q"})
    assert len(charts.fundamentals_trend_chart(df).to_dict()["encoding"]["x"]["axis"]["values"]) == 2


def test_every_reported_figure_has_a_plain_name_in_the_trend_menu():
    from desk.fetch.edgar import FACT_TAGS
    from desk.ui.pages.research_page import TREND_LABELS
    assert set(FACT_TAGS) <= set(TREND_LABELS)
