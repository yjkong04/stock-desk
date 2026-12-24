"""stock-desk dashboard. Run with: ./run-dashboard.sh"""
import streamlit as st

from desk import clock, config, db, game
from desk.ui import guard, theme
from desk.ui.components import fmt_points, show
from desk.ui.pages import (brief, model_performance_page, play_page, portfolio_page, practice_page, research_page,
                           runlog_page, scorecard_page, screening_page, watchlist_page)

st.set_page_config(page_title="stock-desk", layout="centered")
if not guard.is_local_address(st.get_option("server.address")):
    st.error("stock-desk only runs on this Mac. Start it with: ./run-dashboard.sh")
    st.stop()
theme.inject()


# One connection per browser session. Two windows sharing one can read each other's half-finished queries, which
# showed up as wrong point totals and crashes.
@st.cache_resource(scope="session", on_release=lambda conn: conn.close())
def get_conn(path: str):
    return db.connect(path, check_same_thread=False)


conn = get_conn(str(config.DB_PATH))
now = clock.utcnow()


def header() -> None:
    pending = db.count_pending(conn)
    chips = brief.market_chips(conn, now.astimezone(play_page.TZ).date())
    chips.append(f"Open calls <b>{pending}</b>")
    chips.append(f"Points <b>{fmt_points(int(game.settled_picks(conn)['points'].sum()))}</b>")
    show('<div class="sd-bar"><span class="sd-brand">stock-desk</span><span class="sd-chips">'
         + "".join(f'<span class="sd-chip">{c}</span>' for c in chips) + "</span></div>")


def render_holdings(conn, now) -> None:
    # Imported here only: real holdings stay inside this tab and never touch the database.
    from desk.ui.pages import holdings_page
    holdings_page.render()


PAGES = {
    "Play": play_page.render,
    "Practice": practice_page.render,
    "Scorecard": scorecard_page.render,
    "Portfolio": portfolio_page.render,
    "Watchlist": watchlist_page.render,
    "Research": research_page.render,
    "Screening": screening_page.render,
    "Models": model_performance_page.render,
    "Holdings": render_holdings,
    "Run log": runlog_page.render,
}

header()
# Only the open tab runs, so a click in the game doesn't also re-render research, models and holdings.
for tab, render in zip(st.tabs(list(PAGES), key="page", on_change="rerun"), PAGES.values()):
    if tab.open:
        with tab:
            render(conn, now)
