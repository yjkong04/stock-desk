"""Safety nets: no test may touch real holdings, the real data folder, API keys or the network."""
import pytest
import requests
import streamlit as st
import yfinance

from desk import config
from desk.fetch import edgar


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


@pytest.fixture(autouse=True)
def _fresh_streamlit_cache():
    # st.cache_data outlives a test, so one test's "no data" would otherwise be served to the next.
    st.cache_data.clear()


@pytest.fixture(autouse=True)
def _no_sec_throttle(monkeypatch):
    # Fake sessions never reach the SEC, so don't slow the suite down. The throttle has its own test.
    monkeypatch.setattr(edgar, "MIN_REQUEST_INTERVAL_S", 0)


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Fail any test that tries to fetch live data.

    The app catches provider errors and shows "no data", so raising alone would go unnoticed.
    Each attempt is recorded too, and the test fails at teardown if there were any.
    """
    attempts: list[str] = []

    def blocked(name):
        def call(*args, **kwargs):
            attempts.append(name)
            raise RuntimeError(f"Tests must not make live calls ({name})")
        return call

    # requests.get() and friends all go through Session.request; yfinance has its own HTTP client.
    monkeypatch.setattr(requests.Session, "request", blocked("requests"))
    monkeypatch.setattr(yfinance, "download", blocked("yfinance.download"))
    monkeypatch.setattr(yfinance, "Ticker", blocked("yfinance.Ticker"))
    # A developer's .env must not change results: CI has no keys, so no test gets any.
    for key in ("SEC_USER_AGENT", "FINNHUB_API_KEY", "FRED_API_KEY"):
        monkeypatch.setattr(config, key, "")
    yield
    assert not attempts, f"Test tried to fetch live data: {attempts}"
