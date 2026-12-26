"""The dashboard check itself: its copies must be safe, and its expected figures independent of the app.

The browser part isn't run here, because CI has no browser. Run `python -m scripts.dashboard_check run`.
"""
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from scripts.dashboard_check import checks, sandbox, world

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def small_app(tmp_path):
    source = tmp_path / "source"
    (source / "data").mkdir(parents=True)
    (source / "app.py").write_text("")
    (source / "new_file.py").write_text("")
    (source / ".env").write_text("FRED_API_KEY=secret")
    (source / "data" / "desk.db").write_text("real data")
    (source / ".gitignore").write_text("")  # even when nothing is ignored
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    return source


def test_copy_leaves_out_secrets_data_and_history(small_app):
    box = sandbox.copy_app(small_app)
    try:
        assert sorted(p.name for p in box.app.iterdir()) == [".gitignore", "app.py", "new_file.py"]
    finally:
        sandbox.stop(box.home)
    assert not box.home.exists()
    assert (small_app / "data" / "desk.db").read_text() == "real data"


def test_a_copy_can_be_copied_with_its_edits(small_app):
    first = sandbox.copy_app(small_app)
    (first.app / "app.py").write_text("changed = True")
    second = sandbox.copy_app(first.app)
    try:
        assert (second.app / "app.py").read_text() == "changed = True"
    finally:
        sandbox.stop(first.home)
        sandbox.stop(second.home)


def test_stop_refuses_folders_it_did_not_make(tmp_path):
    with pytest.raises(sandbox.SandboxError):
        sandbox.stop(tmp_path)
    assert tmp_path.exists()


def test_stop_keeps_only_the_evidence(small_app):
    box = sandbox.copy_app(small_app)
    box.evidence.mkdir()
    (box.evidence / "after.png").write_text("screenshot")
    try:
        sandbox.stop(box.home)
        assert [p.name for p in box.home.iterdir()] == ["evidence"]
        assert (box.evidence / "after.png").read_text() == "screenshot"
    finally:
        shutil.rmtree(box.home)


def test_stop_deletes_an_empty_evidence_folder(small_app):
    box = sandbox.copy_app(small_app)
    box.evidence.mkdir()
    sandbox.stop(box.home)
    assert not box.home.exists()


def test_version_names_the_commit_and_any_uncommitted_changes(small_app):
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(small_app), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                               "-c", "commit.gpgsign=false", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    assert sandbox.describe_version(small_app) == "code with no commit"
    git("add", "-A")
    git("commit", "-q", "-m", "first")
    commit = git("rev-parse", "HEAD")
    assert sandbox.describe_version(small_app) == commit
    (small_app / "brand_new.py").write_text("")
    assert sandbox.describe_version(small_app) == f"{commit} plus uncommitted changes"

    box = sandbox.copy_app(small_app)
    try:
        assert sandbox.describe_version(box.app) == "a throwaway copy, not a commit"
    finally:
        sandbox.stop(box.home)


def test_settings_blank_out_real_keys_and_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "secret")
    monkeypatch.setenv("DESK_FIDELITY_DIR", "/real/fidelity")
    env = sandbox.Sandbox(tmp_path).env()
    assert env["FINNHUB_API_KEY"] == ""
    assert env["DESK_FIDELITY_DIR"] == str(tmp_path / "fidelity")
    assert env["DESK_DATA_DIR"] == str(tmp_path / "data")


def test_expected_figures_never_use_the_app():
    source = Path(world.__file__).read_text()
    assert not re.search(r"^\s*(from|import) desk\b", source, re.MULTILINE)


def test_ledger_matches_the_app(tmp_path):
    """Loads the made-up data through the app's own ledger and compares it with the independent figures."""
    box = sandbox.copy_app(REPO)
    try:
        sandbox.seed(box)
        conn = sqlite3.connect(box.data / "desk.db")
        value, cash, spy = conn.execute(
            "SELECT portfolio_value, cash, spy_value FROM equity ORDER BY date DESC LIMIT 1").fetchone()
        conn.close()
        with pytest.raises(sandbox.SandboxError, match="already has data"):
            sandbox.seed(box)
    finally:
        sandbox.stop(box.home)
    last = world.simulate()["equity"][-1]
    assert (value, cash, spy) == pytest.approx((last["value"], last["cash"], last["spy"]), abs=0.01)


def test_ledger_by_hand():
    """15% of $25,000 is $3,750, which buys 37.481259 ALFA at $100.05."""
    first = world.simulate()["fills"][0]
    assert first["price"] == pytest.approx(100.05)
    assert first["shares"] == pytest.approx(37.481259, abs=1e-6)


@pytest.mark.parametrize("text, wanted, found", [
    ("In cash 6% $1,200", "6%", True),
    ("Top 5 96%", "6%", False),
    ("Up 1.6%", "6%", False),
    ("Return +10.00% today", "+10.00%", True),
    ("Worth $4,572.71", "$4,572.7", False),
])
def test_figures_are_matched_whole(text, wanted, found):
    assert checks.shows(text, wanted) is found
