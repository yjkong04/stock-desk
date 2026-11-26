"""Holdings (private). Local calculations only: no AI, no network, nothing saved."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from desk import config, holdings
from desk.ui.components import card, esc, fmt_money, show, stat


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
    c1, c2, c3 = st.columns(3)
    with c1, card("h-total"):
        show(stat("Total", fmt_money(total, cents=False), f"From {h.source_name}"))
    with c2, card("h-cash"):
        show(stat("In cash", f"{h.value_of('cash') / total:.0%}", fmt_money(h.value_of("cash"), cents=False)))
    with c3, card("h-top5"):
        show(stat("Top 5 holdings", f"{h.share_of_top(5):.0%}", "of the total, excluding cash"))

    with card("h-positions"):
        show('<p class="sd-card-title">Positions</p>')
        rows = [{"Symbol": p.symbol, "Description": p.description, "Kind": p.kind.capitalize(),
                 "Value": fmt_money(p.value), "Share": f"{p.value / total:.1%}"}
                for p in sorted(h.positions, key=lambda p: -p.value)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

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
