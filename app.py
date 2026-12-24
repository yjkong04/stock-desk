"""stock-desk dashboard. Run with: ./run-dashboard.sh"""
from dataclasses import dataclass
from typing import Callable

import streamlit as st

from desk import clock, config, db, game
from desk.ui import guard, theme
from desk.ui.components import esc, fmt_points, show
from desk.ui.pages import (model_performance_page, play_page, portfolio_page, practice_page, research_page,
                           runlog_page, scorecard_page, screening_page, watchlist_page)

st.set_page_config(page_title="stock-desk", layout="wide")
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


def render_holdings(conn, now) -> None:
    # Imported here only: real holdings stay inside this page and never touch the database.
    from desk.ui.pages import holdings_page
    holdings_page.render()


@dataclass(frozen=True)
class Page:
    title: str
    render: Callable
    intro: str = ""                 # one line under the title, and beside the link in the More menu
    hero: Callable | None = None    # fills the coloured band at the top; without one the band shows title and intro

    @property
    def url(self) -> str:
        return self.title.lower().replace(" ", "-")


MAIN = [
    Page("Play", play_page.render, hero=play_page.render_hero),
    Page("Practice", practice_page.render, hero=practice_page.render_hero),
    Page("Scorecard", scorecard_page.render, hero=scorecard_page.render_hero),
    Page("Portfolio", portfolio_page.render, hero=portfolio_page.render_hero),
]
MORE = {
    "Study stocks": [
        Page("Watchlist", watchlist_page.render, "The stocks the AI follows for you"),
        Page("Research", research_page.render, "Look up any US stock"),
        Page("Screening", screening_page.render, "Filter stocks by growth, margins and price"),
    ],
    "Your account": [
        Page("Holdings", render_holdings, "What you really own, read only on this Mac"),
    ],
    "Behind the scenes": [
        Page("Models", model_performance_page.render, "Whether the forecasts beat a simple average"),
        Page("Run log", runlog_page.render, "What each nightly run did"),
    ],
}


def nav(current: Page) -> None:
    in_more = current not in MAIN
    with st.container(key="nav", horizontal=True, vertical_alignment="center"):
        show('<span class="sd-brand">stock-desk</span>')
        for page in MAIN:
            with st.container(key=f"nav-{'on' if page is current else 'off'}-{page.url}", width="content"):
                st.page_link(LINKS[page.url], label=page.title)
        # The key changes with the page, so the menu closes after a choice.
        with st.container(key=f"nav-{'on' if in_more else 'off'}-more", width="content"):
            with st.popover("More", key=f"more-{current.url}", type="tertiary"):
                for group, pages in MORE.items():
                    show(f'<p class="sd-label">{esc(group)}</p>')
                    for page in pages:
                        st.page_link(LINKS[page.url], label=f"**{page.title}**  \n{page.intro}")
        points = int(game.settled_picks(conn)["points"].sum())
        show(f'<span class="sd-points">{fmt_points(points)} points</span>')


def runner(page: Page) -> Callable[[], None]:
    def run() -> None:
        with st.container(key="band"):
            nav(page)
            if page.hero:
                page.hero(conn, now)
            else:
                show(f'<p class="sd-title">{esc(page.title)}</p><p class="sd-lede">{esc(page.intro)}.</p>')
        page.render(conn, now)
    return run


PAGES = MAIN + [page for pages in MORE.values() for page in pages]
LINKS = {p.url: st.Page(runner(p), title=p.title, url_path=p.url, default=p is PAGES[0]) for p in PAGES}
play_page.PRACTICE_LINK = LINKS["practice"]
# Streamlit runs only the page that is open, so a click in the game doesn't also re-render research and models.
st.navigation(list(LINKS.values()), position="hidden").run()
