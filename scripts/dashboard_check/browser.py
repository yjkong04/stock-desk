"""Small helpers for driving the dashboard in a real browser with Playwright."""
from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Browser, Error, Page, sync_playwright

# Opened at a page's own address, such as /research, Streamlit first looks for these below that address,
# gets a 404, and then finds them at the top. The page loads normally.
STREAMLIT_PROBE = re.compile(r"^https?://[^/]+/[^/]+/_stcore/(health|host-config)$")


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
        """Open a section by its name, from the top row or else from the "More" menu."""
        if not (self._press(section) or (self._press("More") and self._press(section))):
            raise AssertionError(f"There is no way to open the {section!r} section.")
        # Choosing the page that is already open leaves the menu open, covering the page.
        if self.page.locator("[data-testid=stPopoverBody]:visible").count():
            self.page.keyboard.press("Escape")
            self.settle()

    def _press(self, name: str) -> bool:
        starts_with = re.compile(rf"^\W*{re.escape(name)}\b", re.IGNORECASE)
        for role in ("tab", "link", "button"):
            found = self.page.get_by_role(role, name=starts_with).locator("visible=true")  # type: ignore[arg-type]
            if found.count():
                found.first.click()
                self.settle()
                return True
        return False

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

    def second_window(self) -> Dashboard:
        """The same dashboard in another window, as if opened on another device. Close its page when done."""
        browser, size = self.page.context.browser, self.page.viewport_size
        assert browser is not None and size is not None
        home = "/".join(self.page.url.split("/")[:3])
        return _new_window(browser, home, size["width"], size["height"])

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
        try:
            yield _new_window(browser, url, width, height)
        finally:
            browser.close()


def _new_window(browser: Browser, url: str, width: int, height: int) -> Dashboard:
    page = browser.new_page(viewport={"width": width, "height": height})
    page.set_default_timeout(10_000)
    dash = Dashboard(page)
    page.on("pageerror", lambda e: dash.errors.append(f"JavaScript error: {e}"))
    page.on("response", lambda r: dash.errors.append(f"{r.status} for {r.url}")
            if r.status >= 400 and r.url.startswith(url) and not STREAMLIT_PROBE.search(r.url) else None)
    page.goto(url)
    page.get_by_text("stock-desk").first.wait_for(timeout=60_000)
    dash.settle()
    return dash
