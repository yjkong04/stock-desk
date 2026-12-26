"""Altair chart presets: thin lines, green for the subject and blue for SPY or whoever it is compared with."""
from __future__ import annotations

import math

import altair as alt
import pandas as pd

from desk.ui.theme import SANS, TOKENS

RANGES: dict[str, int | None] = {"1W": 7, "1M": 31, "3M": 92, "1Y": 366, "All": None}
_PORTFOLIO, _SPY = "Your paper portfolio", "SPY"


def filter_range(df: pd.DataFrame, key: str, date_col: str = "date") -> pd.DataFrame:
    days = RANGES[key]
    if days is None or df.empty:
        return df
    dates = pd.to_datetime(df[date_col])
    return df[dates >= dates.max() - pd.Timedelta(days, "D")]


def _style(chart):
    return (chart.configure_view(strokeWidth=0)
            .configure_axis(grid=False, domain=False, ticks=False, labelColor=TOKENS["ink_muted"],
                            labelFont=SANS, labelFontSize=11, title=None)
            .configure_axisX(labelFlush=16)
            .configure_axisY(orient="right", grid=True, gridDash=[1, 4], gridColor=TOKENS["quiet"], tickCount=4))


def _date_axis(dates: pd.Series):
    """Month-and-day labels. Over a few days Vega adds ticks at midday, which would print each date twice, so a
    short range gets exactly one tick per day instead."""
    days = sorted(set(dates))
    if len(days) > 8:
        return alt.Axis(format="%b %d", labelAngle=0)
    return alt.Axis(format="%b %d", labelAngle=0, values=[alt.DateTime(year=d.year, month=d.month, date=d.day) for d in days])


def points_chart(df: pd.DataFrame, height: int = 220):
    """Running points: `df` has date, You and Backs every AI call. Stepped, because points only move on result days."""
    d = df.assign(date=pd.to_datetime(df["date"]))
    names = ["You", "Backs every AI call"]
    long = d.melt(id_vars="date", value_vars=names, var_name="player", value_name="points")
    color = alt.Color("player:N", legend=None, scale=alt.Scale(domain=names, range=[TOKENS["gain"], TOKENS["benchmark"]]))
    x = alt.X("date:T", axis=_date_axis(d["date"]))
    y = alt.Y("points:Q", axis=alt.Axis(orient="right", tickCount=4, grid=True, gridDash=[1, 4], gridColor=TOKENS["quiet"]))
    lines = alt.Chart(long).mark_line(strokeWidth=2, interpolate="step-after").encode(x=x, y=y, color=color)
    dots = alt.Chart(long[long["date"] == d["date"].max()]).mark_circle(size=70, opacity=1).encode(x=x, y=y, color=color)
    hover = alt.selection_point(fields=["date"], nearest=True, on="mouseover", empty=False)
    rule = alt.Chart(d).mark_rule(color=TOKENS["ink_muted"]).encode(
        x=x, opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d, %Y"), *(alt.Tooltip(f"{n}:Q") for n in names)],
    ).add_params(hover)
    return (alt.layer(lines, dots, rule).properties(height=height).configure_view(strokeWidth=0)
            .configure_axis(domain=False, ticks=False, labelColor=TOKENS["ink_muted"], labelFont=SANS, labelFontSize=11,
                            title=None))


def equity_chart(df: pd.DataFrame):
    d = df.assign(date=pd.to_datetime(df["date"]))
    long = d.melt(id_vars="date", value_vars=["portfolio_value", "spy_value"], var_name="series", value_name="value")
    long["series"] = long["series"].map({"portfolio_value": _PORTFOLIO, "spy_value": _SPY})
    domain = [_PORTFOLIO, _SPY]
    lines = alt.Chart(long).mark_line(strokeWidth=2).encode(
        x=alt.X("date:T", axis=_date_axis(d["date"])),
        y=alt.Y("value:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format="$,.0f")),
        color=alt.Color("series:N", scale=alt.Scale(domain=domain, range=[TOKENS["gain"], TOKENS["benchmark"]]),
                        legend=None),  # the page names both lines above the chart
    )
    hover = alt.selection_point(fields=["date"], nearest=True, on="mouseover", empty=False)
    rule = alt.Chart(d).mark_rule(color=TOKENS["hairline"]).encode(
        x="date:T",
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d, %Y"),
                 alt.Tooltip("portfolio_value:Q", title="Portfolio", format="$,.2f"),
                 alt.Tooltip("spy_value:Q", title="SPY", format="$,.2f")],
    ).add_params(hover)
    return _style(alt.layer(lines, rule).properties(height=280))


def price_chart(df: pd.DataFrame):
    d = df.assign(date=pd.to_datetime(df["date"]))
    chart = alt.Chart(d).mark_line(strokeWidth=2, color=TOKENS["gain"]).encode(
        x=alt.X("date:T", axis=_date_axis(d["date"])),
        y=alt.Y("close:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format="$,.2f")),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d, %Y"),
                 alt.Tooltip("close:Q", title="Close", format="$,.2f")],
    ).properties(height=220)
    return _style(chart)


def _dollar_label(values: pd.Series) -> str:
    """A Vega expression for axis labels such as $1.95B, with just enough decimals that neighbors differ."""
    largest = values.abs().max()
    size, letter = next(((n, s) for n, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")) if largest >= n), (1, ""))
    step = (values.max() - values.min()) / 4 / size  # about four labels
    decimals = max(0, -math.floor(math.log10(step))) if step > 0 else 2
    return f"format(datum.value / {size:.0f}, '$,.{decimals}f') + '{letter}'"


def _period_axis(dates: pd.Series):
    """Month-and-year labels. With few periods Vega adds ticks inside a month, which would print it twice, so
    each period gets exactly one tick."""
    days = sorted(set(dates))
    if len(days) > 8:
        return alt.Axis(format="%b %Y", labelAngle=0)
    return alt.Axis(format="%b %Y", labelAngle=0, values=[alt.DateTime(year=d.year, month=d.month, date=d.day) for d in days])


def fundamentals_trend_chart(df: pd.DataFrame):
    """One reported fundamentals metric's full history -- a point per filed period, not a
    continuous daily series like price_chart, so points are marked explicitly."""
    d = df.assign(period_end=pd.to_datetime(df["period_end"]))
    chart = alt.Chart(d).mark_line(strokeWidth=2, color=TOKENS["gain"], point=True).encode(
        x=alt.X("period_end:T", axis=_period_axis(d["period_end"])),
        y=alt.Y("value:Q", scale=alt.Scale(zero=False), axis=alt.Axis(labelExpr=_dollar_label(d["value"]))),
        tooltip=[alt.Tooltip("period_end:T", title="Period end", format="%b %d, %Y"),
                 alt.Tooltip("value:Q", title="Value", format="$,.0f"),
                 alt.Tooltip("form:N", title="Form")],
    ).properties(height=200)
    return _style(chart)


def matchup_chart(rows: list[dict], name: str, height: int = 130, decided_on: str | None = None,
                  show_dates: bool = True):
    """A stock against SPY, both starting from 100 and labeled as the change since then. `rows` have date, stock and spy. `decided_on` draws a
    marker at that day. show_dates=False replaces the dates with session numbers, so that nothing in the
    chart, including its tooltip and "show data" table, gives them away."""
    d = pd.DataFrame(rows)
    if show_dates:
        d["date"] = pd.to_datetime(d["date"])
        x = alt.X("date:T", axis=alt.Axis(format="%b %d", labelAngle=0, tickCount=4))
    else:
        d["date"] = range(1, len(d) + 1)
        x = alt.X("date:Q", axis=None, scale=alt.Scale(nice=False, zero=False))
    long = d.melt(id_vars="date", value_vars=["spy", "stock"], var_name="series", value_name="value")
    color = alt.Color("series:N", legend=None, scale=alt.Scale(
        domain=["stock", "spy"], range=[TOKENS["gain"], TOKENS["benchmark"]]))
    y = alt.Y("value:Q", scale=alt.Scale(zero=False), axis=alt.Axis(
        orient="right", tickCount=4, labelExpr="datum.value == 100 ? '0%' : format(datum.value - 100, '+.0f') + '%'", grid=True, gridDash=[1, 4], gridColor=TOKENS["quiet"]))
    lines = alt.Chart(long).mark_line(strokeWidth=2).encode(x=x, y=y, color=color)
    dots = alt.Chart(long[long["date"] == d["date"].max()]).mark_circle(size=70, opacity=1).encode(
        x=x, y=y, color=color)
    hover = alt.selection_point(fields=["date"], nearest=True, on="mouseover", empty=False)
    tooltip = [alt.Tooltip("stock:Q", title=name, format=".1f"), alt.Tooltip("spy:Q", title="SPY", format=".1f")]
    if show_dates:
        tooltip.insert(0, alt.Tooltip("date:T", title="Date", format="%b %d, %Y"))
    rule = alt.Chart(d).mark_rule(color=TOKENS["ink_muted"]).encode(
        x=x, opacity=alt.condition(hover, alt.value(0.6), alt.value(0)), tooltip=tooltip).add_params(hover)
    layers = [lines, dots, rule]
    if decided_on is not None:
        mark = pd.DataFrame({"date": [pd.Timestamp(decided_on)]})
        layers.insert(0, alt.Chart(mark).mark_rule(color=TOKENS["ink_muted"], strokeDash=[4, 4]).encode(x=x))
    return (alt.layer(*layers).properties(height=height).configure_view(strokeWidth=0)
            .configure_axis(domain=False, ticks=False, labelColor=TOKENS["ink_muted"], labelFont=SANS,
                            labelFontSize=11, title=None))


SPARK_W, SPARK_H = 120, 32


def sparkline(df: pd.DataFrame, up: bool):
    """Fixed-size 120x32 line. Streamlit's default autosize is `fit` (padding included) and width="stretch", which
    squeezed a 24px-tall chart to ~14px of plot area inside a stretched strip. Use `pad` with content-sized axes
    so width/height describe the plot area itself, and a non-nice, non-zero y domain so the line fills it."""
    d = df.assign(date=pd.to_datetime(df["date"]))
    return alt.Chart(d).mark_line(strokeWidth=1.5, color=TOKENS["gain" if up else "loss"]).encode(
        x=alt.X("date:T", axis=None),
        y=alt.Y("close:Q", axis=None, scale=alt.Scale(zero=False, nice=False)),
    ).properties(width=SPARK_W, height=SPARK_H, padding={"left": 2, "right": 2, "top": 2, "bottom": 2},
                 autosize=alt.AutoSizeParams(type="pad", contains="content")).configure_view(strokeWidth=0)
