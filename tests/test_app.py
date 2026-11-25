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
    assert len(at.tabs) == 7
