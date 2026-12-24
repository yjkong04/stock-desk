"""Small helpers for driving the dashboard in a real browser with Playwright."""
from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Error, Page, sync_playwright


@dataclass
class Dashboard:
    page: Page
    errors: list[str] = field(default_factory=list)   # JavaScript errors and failed local requests

    def settle(self) -> None:
        """Wait until the app has finished rerunning and the page has stopped changing.

        Streamlit adds tables and charts a moment after it says it's done, so being "done" isn't enough.
        """
        same, last = 0, None
        self.page.wait_for_timeout(250)  # a click takes a moment to start the rerun
        for _ in range(300):             # 45 seconds at most
            now = self.page.evaluate("""() => {
                const app = document.querySelector('[data-testid=stApp]');
                const tables = [...document.querySelectorAll('[data-testid=stDataFrame]')]
                    .filter(e => e.checkVisibility());
                const busy = !app || app.getAttribute('data-test-script-state') === 'running'
                    || document.querySelector('[data-testid=stSkeleton]')
                    || tables.some(t => !t.querySelector('[role=gridcell]'));
                return busy ? null : document.body.innerText + tables.map(t => t.textContent).join();
            }""")
            same = same + 1 if now is not None and now == last else 0
            if same == 3:
                return
            last = now
            self.page.wait_for_timeout(150)
        raise AssertionError("The page was still changing after 45 seconds.")

    def go(self, section: str) -> None:
        """Open a section by its name, whether the page offers it as a tab, a link or a button."""
        name = re.compile(rf"^\W*{re.escape(section)}\b", re.IGNORECASE)
        for role in ("tab", "link", "button"):
            found = self.page.get_by_role(role, name=name).locator("visible=true")  # type: ignore[arg-type]
            if found.count():
                found.first.click()
                self.settle()
                return
        raise AssertionError(f"There is no way to open the {section!r} section.")

    def text(self) -> str:
        """What a person can read now, including tables, with whitespace and minus signs evened out.

        Streamlit draws tables as pictures. Their cells are read from the copy it keeps for screen readers.
        """
        raw = self.page.evaluate("""() => {
            const shown = e => e.checkVisibility();
            const cells = [...document.querySelectorAll('[data-testid=stDataFrame]')].filter(shown)
                .flatMap(t => [...t.querySelectorAll('[role=columnheader],[role=gridcell]')].map(c => c.textContent));
            return document.body.innerText + '\\n' + cells.join(' | ');
        }""")
        return " ".join(raw.replace("\u2212", "-").split())

    def tables(self) -> list[list[list[str]]]:
        """Each visible table as rows of cell text. The first row is the header."""
        return self.page.evaluate("""() => [...document.querySelectorAll('[data-testid=stDataFrame]')]
            .filter(e => e.checkVisibility())
            .map(t => [...t.querySelectorAll('[role=row]')].map(r =>
                [...r.querySelectorAll('[role=columnheader],[role=gridcell]')]
                    .map(c => c.textContent.replaceAll('\\u2212', '-').trim())))""")

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=path, full_page=True)


@contextmanager
def open_dashboard(url: str, width: int = 1280, height: int = 2600) -> Iterator[Dashboard]:
    """A tall window, because Streamlit scrolls inside the page and a screenshot stops at its edge."""
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as e:
            raise RuntimeError("Playwright has no browser yet. Run: uv run playwright install chromium") from e
        page = browser.new_page(viewport={"width": width, "height": height})
        page.set_default_timeout(10_000)
        dash = Dashboard(page)
        page.on("pageerror", lambda e: dash.errors.append(f"JavaScript error: {e}"))
        page.on("response", lambda r: dash.errors.append(f"{r.status} for {r.url}")
                if r.status >= 400 and r.url.startswith(url) else None)
        page.goto(url)
        page.get_by_text("stock-desk").first.wait_for(timeout=60_000)
        dash.settle()
        try:
            yield dash
        finally:
            browser.close()
