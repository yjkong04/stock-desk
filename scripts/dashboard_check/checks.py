"""The routine part of a verification: open every section, compare the figures, use the controls.

These look for what a page must say and do, not how it is laid out, so most survive a redesign. They are
the starting point for the dashboard-verifier agent, not a replacement for it.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Error, Locator

from scripts.dashboard_check import world
from scripts.dashboard_check.browser import Dashboard, open_dashboard
from scripts.dashboard_check.sandbox import Sandbox

SECTIONS = ["Play", "Practice", "Scorecard", "Portfolio", "Watchlist", "Research", "Screening", "Models",
            "Holdings", "Run log"]


@dataclass(frozen=True)
class Result:
    section: str
    what: str
    ok: bool
    detail: str = ""


class Report:
    def __init__(self) -> None:
        self.results: list[Result] = []

    def add(self, section: str, what: str, ok: bool, detail: str = "") -> None:
        self.results.append(Result(section, what, ok, "" if ok else detail))

    def attempt(self, section: str, what: str, action: Callable[[], None]) -> None:
        """Run one check. A missing control or a timeout is a failure of that check, not of the whole run."""
        try:
            action()
            self.add(section, what, True)
        except (AssertionError, Error) as e:
            self.add(section, what, False, str(e).strip().split("\n")[0])

    @property
    def failures(self) -> list[Result]:
        return [r for r in self.results if not r.ok]


def shows(text: str, wanted: str) -> bool:
    """True if `wanted` is on screen as a whole figure: "6%" must not be found inside "96%" or "1.6%"."""
    before = r"(?<![\d.,+\-$])" if wanted[0].isdigit() else ""
    return re.search(before + re.escape(wanted) + r"(?!\d)", text) is not None


def need(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def rows_sql(box: Sandbox, sql: str) -> list[tuple]:
    conn = sqlite3.connect(box.data / "desk.db")
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


# --- reading -------------------------------------------------------------------
def read_every_section(dash: Dashboard, report: Report, shots: Path) -> None:
    expected = world.expected()
    for n, section in enumerate(SECTIONS, 1):
        try:
            dash.go(section)
        except (AssertionError, Error) as e:
            report.add(section, "opens", False, str(e).split("\n")[0])
            continue
        crash = dash.page.locator("[data-testid=stException]:visible")
        report.add(section, "opens without an error", crash.count() == 0,
                   crash.first.inner_text()[:300] if crash.count() else "")
        text = dash.text()
        dash.screenshot(shots / f"{n:02d}-{section.lower().replace(' ', '-')}.png")
        for what, wanted in expected.get(section, {}).items():
            report.add(section, what, shows(text, wanted), f"expected {wanted!r}, which isn't on the page")
        if section != "Holdings":
            private = [s for s in ("HIFEX", "LOWEX", "DLTA") if s in text]
            report.add(section, "shows no private holdings", not private, f"shows {private}")
        report.add(section, "hides the account number", world.ACCOUNT_NUMBER not in text, "shows it")


def check_portfolio_shares(dash: Dashboard) -> None:
    dash.go("Portfolio")
    text = dash.text().replace(",", "")
    for ticker, shares in world.expected_shares().items():
        shown = re.search(rf"{ticker} ([\d.]+) shares at", text)
        need(shown is not None and abs(float(shown[1]) - shares) < 0.001,
             f"expected {shares:.4f} {ticker} shares, shown {shown[1] if shown else 'none'}")


def check_scorecard(dash: Dashboard, horizon: str, label: str) -> None:
    dash.go("Scorecard")
    dash.page.get_by_role("radio", name=label).or_(dash.page.get_by_role("button", name=label)).first.click()
    dash.settle()
    text = dash.text()
    for group, (calls, average, beat) in world.expected_scorecard(horizon).items():
        result = f"{average} on average, {calls} {'call' if calls == 1 else 'calls'} {beat}"
        wanted = f"{group} {result if calls else 'No results yet'}"
        need(wanted in text, f"expected {wanted!r}, which isn't on the page")


# --- using the controls --------------------------------------------------------
def row_with(dash: Dashboard, text: str) -> Locator:
    """The row for one stock in a list that has buttons beside each stock."""
    return dash.page.locator("[class*=st-key-row-]:visible").filter(has_text=text)


def choose(dash: Dashboard, ticker: str, answer: str) -> Locator:
    """Press Yes or No beside an open call. Returns the ticket, where the pick can be locked in."""
    # Streamlit nests two button elements where a button has a tooltip, so take the first.
    row_with(dash, f"Will {ticker} ").get_by_role("button", name=answer, exact=True).first.click()
    dash.settle()
    ticket = dash.page.locator(".st-key-ticket")
    need(f"Will {ticker} " in ticket.inner_text(), f"pressing {answer} beside {ticker} didn't open its ticket")
    return ticket


def pick(dash: Dashboard, box: Sandbox, ticker: str, answer: str, status: str, note: str) -> None:
    """Answer one open call. Nothing may be saved until the pick is locked in."""
    def saved() -> list[tuple]:
        return rows_sql(box, f"SELECT status, decision_note FROM proposals WHERE id >= 7 AND ticker='{ticker}'")

    dash.go("Play")
    ticket = choose(dash, ticker, answer)
    need(saved() == [("pending", None)], f"{ticker} was decided before the pick was locked in")
    ticket.get_by_role("textbox").fill(note)
    ticket.get_by_role("textbox").press("Tab")
    dash.settle()
    ticket.get_by_role("button", name="Lock in pick").click()
    dash.settle()
    need(saved() == [(status, note)], f"expected {ticker} saved as {status} with the note; saved {saved()}")
    need(row_with(dash, f"Will {ticker} ").count() == 0, f"{ticker} is still open after locking in {answer}")


def thesis_is_plain_text(dash: Dashboard) -> None:
    dash.go("Play")
    choose(dash, "ALFA", "Yes")
    need("Margins <b>peaked</b> last quarter." in dash.text(), "the HTML in ALFA's thesis isn't shown as typed")


def answer_stays_with_its_stock(dash: Dashboard, box: Sandbox) -> None:
    """Choose Yes for ALFA in a second window, decide ALFA in the first, then touch the second again.

    The second window moves on to the next call, NEWX, which must open with no answer chosen.
    """
    other = dash.second_window()
    try:
        other.go("Play")
        choose(other, "ALFA", "Yes")
        pick(dash, box, "ALFA", "Yes", "approved", "Taking profit")
        other.page.get_by_role("radio", name="1M").or_(other.page.get_by_role("button", name="1M")).first.click()
        other.settle()
        ticket = other.page.locator(".st-key-ticket")
        need("Will NEWX " in ticket.inner_text(), "the second window didn't move on to the next open call")
        need(ticket.get_by_role("button", name="Lock in pick").count() == 0,
             "the Yes chosen for ALFA moved to NEWX and is ready to lock in")
    finally:
        other.page.close()


def practice_round(dash: Dashboard) -> None:
    """Say Yes, then check the verdict against the two returns shown with it."""
    dash.go("Practice")
    dash.page.get_by_role("button", name=re.compile("^Yes")).locator("visible=true").first.click()
    dash.settle()
    found = re.search(r"(Right|Wrong)\. (\w+) (?:beat|didn't beat) SPY\. ([+-][\d.]+)% against ([+-][\d.]+)% for SPY",
                      dash.text())
    need(found is not None, "answering didn't show a verdict with both returns")
    assert found is not None
    verdict, ticker, stock, spy = found.groups()
    need(float(stock) == float(spy) or (verdict == "Right") == (float(stock) > float(spy)),
         f"said {verdict} to Yes, but {ticker} made {stock}% against {spy}% for SPY")


def add_to_watchlist(dash: Dashboard, box: Sandbox) -> None:
    dash.go("Watchlist")
    dash.page.get_by_role("textbox", name="Add a ticker").fill("echo")
    dash.page.get_by_role("button", name="Add", exact=True).click()
    dash.settle()
    need(row_with(dash, "ECHO").count() > 0, "ECHO isn't on the page after adding it")
    need(("ECHO",) in rows_sql(box, "SELECT ticker FROM watchlist WHERE active=1"), "ECHO wasn't saved")


def refuse_bad_ticker(dash: Dashboard, box: Sandbox) -> None:
    dash.go("Watchlist")
    dash.page.get_by_role("textbox", name="Add a ticker").fill("not a ticker!")
    dash.page.get_by_role("button", name="Add", exact=True).click()
    dash.settle()
    need("doesn't look like a ticker" in dash.text(), "no message about the bad ticker")
    need(len(rows_sql(box, "SELECT 1 FROM watchlist WHERE ticker LIKE 'NOT%'")) == 0, "the bad ticker was saved")


def remove_from_watchlist(dash: Dashboard, box: Sandbox) -> None:
    dash.go("Watchlist")
    before = {t for (t,) in rows_sql(box, "SELECT ticker FROM watchlist WHERE active=1")}
    row_with(dash, "BRVO").get_by_role("button", name="Remove").first.click()
    dash.settle()
    after = {t for (t,) in rows_sql(box, "SELECT ticker FROM watchlist WHERE active=1")}
    need(before - after == {"BRVO"}, f"pressing Remove on BRVO removed {sorted(before - after) or 'nothing'}")


def add_back_to_watchlist(dash: Dashboard, box: Sandbox) -> None:
    """BRVO was removed just before. Its old record is still stored, which adding it again must handle."""
    dash.go("Watchlist")
    dash.page.get_by_role("textbox", name="Add a ticker").fill("BRVO")
    dash.page.get_by_role("button", name="Add", exact=True).click()
    dash.settle()
    need(("BRVO",) in rows_sql(box, "SELECT ticker FROM watchlist WHERE active=1"), "BRVO didn't come back")


def missing_is_not_zero(dash: Dashboard) -> None:
    dash.go("Screening")
    rows = [dict(zip(table[0], row)) for table in dash.tables() for row in table[1:]]
    echo = next((r for r in rows if r.get("Ticker") == "ECHO"), None)
    need(echo is not None, "ECHO isn't in the results")
    assert echo is not None
    shown = {name: echo.get(name) for name in ("Market cap ($B)", "Revenue growth (YoY)")}
    need(all(value == "-" for value in shown.values()), f"ECHO has no such figures, but the table shows {shown}")


def search_companies(dash: Dashboard) -> None:
    dash.go("Watchlist")
    search = dash.page.get_by_role("textbox", name="Search by company name")
    search.fill("charlie")
    search.press("Enter")
    dash.settle()
    need("Charlie Chips Inc" in dash.text(), "searching for 'charlie' didn't find Charlie Chips Inc")


def research_another(dash: Dashboard) -> None:
    dash.go("Research")
    field = dash.page.get_by_role("textbox", name="Ticker", exact=True)
    field.fill("chrl")
    field.press("Enter")
    dash.settle()
    text = dash.text()
    need("Charlie Chips Inc" in text, "typing chrl didn't open Charlie Chips Inc")
    need(shows(text, "+10.00%"), "CHRL's total return should be +10.00% (100 to 110 in today's shares)")
    need("Not enough data for an overall score" in text and "Out of 100" not in text,
         "CHRL has prices but no financial statements, so it shouldn't get an overall score")


def notes_are_kept(dash: Dashboard, note: str) -> None:
    dash.go("Research")
    dash.page.get_by_role("textbox", name="Notes").fill(note)
    dash.page.get_by_role("textbox", name="Notes").press("Tab")
    dash.settle()
    dash.page.get_by_role("button", name="Save notes").click()
    dash.settle()
    dash.page.reload()
    dash.page.get_by_text("stock-desk").first.wait_for()
    dash.settle()
    dash.go("Research")
    field = dash.page.get_by_role("textbox", name="Ticker", exact=True)
    if field.input_value().upper() != "CHRL":
        field.fill("CHRL")
        field.press("Enter")
        dash.settle()
    kept = dash.page.get_by_role("textbox", name="Notes").input_value()
    need(kept == note, f"after reloading, the notes read {kept!r}")


def typing_is_not_called_saved(dash: Dashboard) -> None:
    dash.go("Research")
    box = dash.page.get_by_role("textbox", name="Notes")
    need("Saved." in dash.text(), "saved notes aren't labelled as saved")
    box.press("End")
    box.press_sequentially(" and more")
    dash.settle()
    need("Saved." not in dash.text(), "the page still says Saved. while unsaved text is in the box")
    box.press("Tab")
    dash.settle()
    need("Not saved yet." in dash.text(), "unsaved text isn't labelled as unsaved")


def newer_notes_survive(dash: Dashboard, box: Sandbox) -> None:
    """Two windows on one stock's notes. Saving in the older one must not replace what the newer one saved."""
    def write(window: Dashboard, note: str) -> None:
        window.page.get_by_role("textbox", name="Notes").fill(note)
        window.page.get_by_role("button", name="Save notes").click()
        window.settle()

    dash.go("Research")
    ticker = dash.page.get_by_role("textbox", name="Ticker", exact=True).input_value().upper()
    other = dash.second_window()
    try:
        other.go("Research")
        field = other.page.get_by_role("textbox", name="Ticker", exact=True)
        field.fill(ticker)
        field.press("Enter")
        other.settle()
        write(dash, "The newer note")
        write(other, "A draft in the older window")
        saved = rows_sql(box, f"SELECT notes FROM research_notes WHERE ticker='{ticker}'")
        need(saved == [("The newer note",)], f"the older window's save left {saved} in place of the newer note")
        need("changed in another window" in other.text(), "the older window doesn't say why it didn't save")
    finally:
        other.page.close()


def menu_closes(dash: Dashboard) -> None:
    dash.go("Models")
    dash.page.get_by_role("button", name=re.compile("More")).first.click()
    dash.page.get_by_role("link", name=re.compile("Models")).click()
    dash.settle()
    need(dash.page.locator("[data-testid=stPopoverBody]:visible").count() == 0,
         "choosing the page that is already open leaves the menu over it")


def narrow_screen(dash: Dashboard) -> None:
    """Raising the lowest net margin by one step must drop only ECHO, which has the lowest."""
    dash.go("Screening")
    slider = dash.page.locator("[data-testid=stSlider]").filter(has_text="Net margin").get_by_role("slider").first
    slider.focus()
    slider.press("ArrowRight")
    dash.settle()
    text = dash.text()
    need("3 of 4 candidates" in text, "narrowing net margin by one step should leave 3 of 4 candidates")
    need("Echo Energy Inc" not in text, "ECHO is still listed although it fails the filter")


def capital_is_locked(dash: Dashboard) -> None:
    dash.go("Portfolio")
    dash.page.get_by_text("Settings", exact=True).locator("visible=true").first.click()
    dash.settle()
    need(dash.page.get_by_role("spinbutton", name="Starting capital").is_disabled(),
         "starting capital can be edited after trading has started")


def chart_range(dash: Dashboard) -> None:
    dash.go("Portfolio")
    chart = dash.page.locator("[data-testid=stVegaLiteChart]:visible").first
    before = chart.screenshot()
    dash.page.get_by_role("radio", name="1W").or_(dash.page.get_by_role("button", name="1W")).first.click()
    dash.settle()
    need(chart.screenshot() != before, "choosing 1W didn't change the chart")


def run(box: Sandbox, shots: Path) -> Report:
    shots.mkdir(parents=True, exist_ok=True)
    report = Report()
    with open_dashboard(box.url) as dash:
        read_every_section(dash, report, shots)
        step = report.attempt
        step("Portfolio", "share counts are right", lambda: check_portfolio_shares(dash))
        for horizon, label in (("1w", "1 week"), ("1m", "1 month"), ("3m", "3 months")):
            step("Scorecard", f"{label} results are right",
                 lambda horizon=horizon, label=label: check_scorecard(dash, horizon, label))
        step("Portfolio", "the chart follows the chosen range", lambda: chart_range(dash))
        step("Portfolio", "starting capital is locked after a trade", lambda: capital_is_locked(dash))
        step("Screening", "missing figures are shown as missing", lambda: missing_is_not_zero(dash))
        step("Screening", "narrowing a filter drops the right company", lambda: narrow_screen(dash))
        step("Watchlist", "searching finds a company", lambda: search_companies(dash))
        step("Research", "another ticker can be opened", lambda: research_another(dash))
        step("Research", "notes survive a reload", lambda: notes_are_kept(dash, "First note"))
        step("Research", "edited notes survive a reload", lambda: notes_are_kept(dash, "Second note"))
        step("Research", "unsaved typing isn't called saved", lambda: typing_is_not_called_saved(dash))
        step("Research", "an older window can't replace newer notes", lambda: newer_notes_survive(dash, box))
        step("Whole app", "the More menu closes after a choice", lambda: menu_closes(dash))
        step("Practice", "a round can be played", lambda: practice_round(dash))
        step("Play", "HTML in a thesis is shown as plain text", lambda: thesis_is_plain_text(dash))
        step("Play", "Yes approves the call, and a second window's answer stays with its stock",
             lambda: answer_stays_with_its_stock(dash, box))
        step("Play", "No rejects the call and keeps the note",
             lambda: pick(dash, box, "NEWX", "No", "rejected", "Not enough data"))
        step("Watchlist", "a ticker can be added", lambda: add_to_watchlist(dash, box))
        step("Watchlist", "a bad ticker is refused", lambda: refuse_bad_ticker(dash, box))
        step("Watchlist", "Remove removes the right ticker", lambda: remove_from_watchlist(dash, box))
        step("Watchlist", "a removed ticker can be added back", lambda: add_back_to_watchlist(dash, box))
        crashed = dash.page.locator("[data-testid=stException]").count()
        report.add("Whole app", "no error after using the controls", crashed == 0, "an error box is on the page")
        report.add("Whole app", "no browser errors", not dash.errors, "; ".join(dash.errors[:3]))
    stored = (box.data / "desk.db").read_bytes()
    report.add("Holdings", "holdings stay out of the database", b"HIFEX" not in stored, "found in desk.db")
    return report


def markdown(report: Report) -> str:
    failed = report.failures
    lines = [f"{len(report.results) - len(failed)} of {len(report.results)} checks passed.", ""]
    lines += [f"- FAILED {r.section}: {r.what}. {r.detail}" for r in failed]
    return "\n".join(lines) + "\n"
