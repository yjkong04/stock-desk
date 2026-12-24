"""Holdings (private). Local calculations only: no AI, no network, nothing saved."""
from __future__ import annotations

import streamlit as st

from desk import config, holdings
from desk.ui.components import card, esc, fact_row, fmt_money, option_row, show


def render() -> None:
    show('<p class="sd-muted">Read from your Fidelity export on this Mac each time the dashboard loads. '
         'Nothing here is saved, sent to the AI, or sent anywhere else.</p>')
    path = holdings.latest_csv(config.FIDELITY_DIR)
    if path is None:
        with card("holdings-none"):
            show('<p class="sd-muted">No Fidelity export found in ~/Documents/Finance/fidelity.</p>')
        return
    try:
        h = holdings.load(path)
    except holdings.HoldingsError as e:
        with card("holdings-error"):
            show(f'<p class="sd-muted">{esc(e)}</p>')
        return

    total = h.total
    if total <= 0:
        show('<p class="sd-muted">The export has no positions with a positive value.</p>')
        return
    main, side = st.columns([2.36, 1], gap="large")
    with side, card("h-summary"):
        show('<p class="sd-card-title">Summary</p>'
             + fact_row("Total", fmt_money(total, cents=False), f"From {h.source_name}")
             + fact_row("In cash", f"{h.value_of('cash') / total:.0%}", value_sub=fmt_money(h.value_of("cash"), cents=False))
             + fact_row("Top 5 holdings", f"{h.share_of_top(5):.0%}", "of the total, excluding cash"))
    with main:
        show(f'<p class="sd-cols">Positions ({len(h.positions)})</p>'
             + "".join(option_row(p.symbol, f"{p.description}, {p.kind}", p.value / total, fmt_money(p.value))
                       for p in sorted(h.positions, key=lambda p: -p.value)))

    ratios = holdings.load_expense_ratios(config.EXPENSE_RATIOS_PATH)
    flags = holdings.fee_flags(h, ratios)
    with card("h-fees"):
        show('<p class="sd-card-title">Fees</p>')
        if flags:
            show("".join(f'<p class="sd-body">{esc(f.symbol)} · {f.expense_ratio_pct:.2f}% a year · '
                         f'about {fmt_money(f.annual_cost, cents=False)} a year on {fmt_money(f.value, cents=False)}</p>'
                         for f in flags))
            yearly = sum(f.annual_cost for f in flags)
            show(f'<p class="sd-muted">Together about {fmt_money(yearly, cents=False)} a year. '
                 'A broad index fund typically charges around 0.03%.</p>')
        else:
            show('<p class="sd-muted">No high-fee funds found among the funds with a known expense ratio.</p>')
        unknown = holdings.unknown_funds(h, ratios)
        if unknown:
            show(f'<p class="sd-muted">No expense ratio on file for: {esc(", ".join(unknown))}. '
                 'Add them to data/expense_ratios.csv to check their fees.</p>')
