from pathlib import Path

import pytest

from desk import config
from tests.helpers import go_to, open_app

PAGES = ["Play", "Practice", "Scorecard", "Portfolio", "Watchlist", "Research", "Screening", "Holdings", "Models",
         "Run log"]


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_on_an_empty_database(page, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = open_app(page)
    assert not at.exception
    links = [link.proto.label.split("**")[1] if "**" in link.proto.label else link.proto.label
             for link in at.get("page_link")]
    assert links == PAGES  # every page is one or two clicks away from every other
    menu = [link.proto.label for link in at.get("popover")[0].get("page_link")]
    assert len(menu) == 6 and all("**" in label for label in menu)


def test_each_browser_session_gets_its_own_database_connection(tmp_path, monkeypatch):
    from streamlit.testing.v1.local_script_runner import LocalScriptRunner

    from desk import db

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    # AppTest gives every app the same session id, so name the sessions here.
    session = {"id": "window 1"}
    init = LocalScriptRunner.__init__

    def init_with_session(self, *args, **kwargs):
        init(self, *args, **kwargs)
        self._session_id = session["id"]

    monkeypatch.setattr(LocalScriptRunner, "__init__", init_with_session)
    opened = []
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: opened.append(real(*a, **k)) or opened[-1])
    first = open_app()
    go_to(first, "Practice")
    assert len(opened) == 1
    session["id"] = "window 2"
    open_app()
    assert len(opened) == 2


def test_seeded_app_escapes_html_and_approves(tmp_path, monkeypatch):
    from datetime import date, datetime, timezone

    from desk import db, portfolio
    from tests.helpers import make_proposal, seed_prices

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    conn = db.connect(config.DB_PATH)
    seed_prices(conn, "SPY", {date(2026, 11, 23): (399.0, 400.0), date(2026, 11, 24): (401.0, 404.0)})
    now = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
    run_id = db.create_run(conn, date(2026, 11, 24), "nightly", now)
    db.finish_run(conn, run_id, "ok", "<img src=x onerror=alert(1)>", now)
    portfolio.mark_to_market(conn, date(2026, 11, 24))
    pid = make_proposal(conn)
    conn.execute("UPDATE proposals SET thesis=? WHERE id=?", ("<script>alert(1)</script>", pid))
    conn.commit()
    conn.close()

    at = open_app()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert not any("<script>" in t or "<img src=x" in t for t in texts)
    assert any("&lt;script&gt;" in t for t in texts)
    assert any("&lt;img src=x" in m.value for m in open_app("Run log").markdown)

    next(b for b in at.button if b.key == f"yes-{pid}").click()
    at.run()
    assert not at.exception
    check = db.connect(config.DB_PATH)
    assert check.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()[0] == "pending"  # not locked in
    check.close()
    next(b for b in at.button if b.key == f"lock-{pid}").click()
    at.run()
    assert not at.exception
    check = db.connect(config.DB_PATH)
    assert check.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()[0] == "approved"
    check.close()


def test_holdings_page_renders_synthetic_export_without_account_number(tmp_path, monkeypatch):
    import shutil

    fid = tmp_path / "fidelity"
    fid.mkdir()
    shutil.copy(Path(__file__).parent / "fixtures" / "fidelity_synthetic.csv", fid / "export.csv")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", fid)
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = open_app("Holdings")
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("BBBBX" in t for t in texts)
    assert not any("X00000000" in t for t in texts)
    assert not any("X00000000" in str(df.value.to_dict()) for df in at.dataframe)


def test_holdings_page_unreadable_export_shows_friendly_message(tmp_path, monkeypatch):
    fid = tmp_path / "fidelity"
    fid.mkdir()
    (fid / "bad.csv").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", fid)
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = open_app("Holdings")
    assert not at.exception
    assert any("Couldn&#x27;t read the Fidelity export" in m.value or "Couldn't read the Fidelity export" in m.value
               for m in at.markdown)


def test_app_refuses_to_run_on_a_non_local_address(tmp_path, monkeypatch):
    import streamlit as st

    real = st.get_option
    monkeypatch.setattr(st, "get_option", lambda key: "0.0.0.0" if key == "server.address" else real(key))
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    at = open_app()
    assert not at.exception
    assert any("only runs on this Mac" in e.value for e in at.error)
    assert not at.get("page_link")
    assert not (tmp_path / "desk.db").exists()


def test_is_local_address():
    from desk.ui.guard import is_local_address

    assert is_local_address("127.0.0.1") and is_local_address("localhost")
    assert not is_local_address("0.0.0.0")
    assert not is_local_address(None)
    assert not is_local_address("")


def test_switching_pages_keeps_unsaved_notes_and_filters(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from desk import db
    from tests.helpers import fake_research_without_data

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    fake_research_without_data(monkeypatch)
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for t in ("AAA", "BBB"):
        db.add_ticker(conn, t, now)
    db.upsert_universe_candidates(conn, [{"ticker": t, "name": t} for t in ("AAA", "BBB")], now)
    db.upsert_universe_metrics(conn, [
        {"ticker": t, "metric_key": "net_margin", "value": v, "category": "profitability", "as_of": None,
         "source": "test", "retrieved_at": "2026-01-01"} for t, v in (("AAA", 0.1), ("BBB", 0.3))])
    conn.close()

    def go(page):
        go_to(at, page)
        assert not at.exception

    at = open_app("Research")
    at.text_area(key="notes-AAA").set_value("half-written thesis").run()
    go("Screening")
    at.slider(key="screen-net_margin").set_value((15.0, 30.0)).run()
    go("Watchlist")
    at.selectbox(key="watch-detail").set_value("BBB").run()
    go("Play")
    go("Research")
    assert at.text_area(key="notes-AAA").value == "half-written thesis"
    go("Screening")
    assert at.slider(key="screen-net_margin").value == (15.0, 30.0)
    go("Watchlist")
    assert at.selectbox(key="watch-detail").value == "BBB"
