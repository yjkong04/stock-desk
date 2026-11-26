"""Privacy safety net: no test may touch real holdings or the real data folder."""
import pytest

from desk import config


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path, monkeypatch):
    # Tests that need their own paths set them afterwards; monkeypatch keeps the last value.
    base = tmp_path / "_desk"
    data = base / "data"
    monkeypatch.setattr(config, "FIDELITY_DIR", base / "no-fidelity-here")
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "DB_PATH", data / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", data / "raw")
    monkeypatch.setattr(config, "LOG_DIR", data / "logs")
    monkeypatch.setattr(config, "LOCK_PATH", data / "nightly.lock")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", data / "expense_ratios.csv")
