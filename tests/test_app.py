from pathlib import Path

from streamlit.testing.v1 import AppTest

from desk import config


def test_app_renders_without_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    assert len(at.tabs) == 10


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

    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert not any("<script>" in t or "<img src=x" in t for t in texts)
    assert any("&lt;script&gt;" in t for t in texts)
    assert any("&lt;img src=x" in t for t in texts)

    next(b for b in at.button if b.key == f"approve-{pid}").click()
    at.run()
    assert not at.exception
    check = db.connect(config.DB_PATH)
    assert check.execute("SELECT status FROM proposals WHERE id=?", (pid,)).fetchone()[0] == "approved"
    check.close()


def test_holdings_tab_renders_synthetic_export_without_account_number(tmp_path, monkeypatch):
    import shutil

    fid = tmp_path / "fidelity"
    fid.mkdir()
    shutil.copy(Path(__file__).parent / "fixtures" / "fidelity_synthetic.csv", fid / "export.csv")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", fid)
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert any("BBBBX" in t for t in texts)
    assert not any("X00000000" in t for t in texts)
    assert not any("X00000000" in str(df.value.to_dict()) for df in at.dataframe)


def test_holdings_tab_unreadable_export_shows_friendly_message(tmp_path, monkeypatch):
    fid = tmp_path / "fidelity"
    fid.mkdir()
    (fid / "bad.csv").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", fid)
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    assert any("Couldn&#x27;t read the Fidelity export" in m.value or "Couldn't read the Fidelity export" in m.value
               for m in at.markdown)


def test_app_refuses_to_run_on_a_non_local_address(tmp_path, monkeypatch):
    import streamlit as st

    real = st.get_option
    monkeypatch.setattr(st, "get_option", lambda key: "0.0.0.0" if key == "server.address" else real(key))
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    assert any("only runs on this Mac" in e.value for e in at.error)
    assert len(at.tabs) == 0
    assert not (tmp_path / "desk.db").exists()


def test_is_local_address():
    from desk.ui.guard import is_local_address

    assert is_local_address("127.0.0.1") and is_local_address("localhost")
    assert not is_local_address("0.0.0.0")
    assert not is_local_address(None)
    assert not is_local_address("")
