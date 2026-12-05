"""stock-desk dashboard. Run with: ./run-dashboard.sh"""
import streamlit as st

from desk import clock, config, db
from desk.ui import guard, theme
from desk.ui.pages import (brief, model_performance_page, portfolio_page, proposals_page, research_page,
                           runlog_page, scorecard_page, screening_page, watchlist_page)

st.set_page_config(page_title="stock-desk", layout="centered")
if not guard.is_local_address(st.get_option("server.address")):
    st.error("stock-desk only runs on this Mac. Start it with: ./run-dashboard.sh")
    st.stop()
theme.inject()


@st.cache_resource
def get_conn(path: str):
    return db.connect(path, check_same_thread=False)


conn = get_conn(str(config.DB_PATH))
now = clock.utcnow()
pending = db.count_pending(conn)

st.markdown("# stock-desk")
tabs = st.tabs(["Brief", f"Proposals ({pending})" if pending else "Proposals", "Portfolio", "Scorecard",
                "Watchlist", "Research", "Screening", "Model Performance", "Holdings", "Run log"])
with tabs[0]:
    brief.render(conn, now)
with tabs[1]:
    proposals_page.render(conn, now)
with tabs[2]:
    portfolio_page.render(conn, now)
with tabs[3]:
    scorecard_page.render(conn, now)
with tabs[4]:
    watchlist_page.render(conn, now)
with tabs[5]:
    research_page.render(conn, now)
with tabs[6]:
    screening_page.render(conn, now)
with tabs[7]:
    model_performance_page.render(conn, now)
with tabs[8]:
    # Imported here only: real holdings stay inside this tab and never touch the database.
    from desk.ui.pages import holdings_page
    holdings_page.render()
with tabs[9]:
    runlog_page.render(conn, now)
