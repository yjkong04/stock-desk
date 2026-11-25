import os
import plistlib
import subprocess
from pathlib import Path

import pytest

from scripts import install_launchd


def test_plist_runs_nightly_at_midnight_and_ten():
    data = plistlib.loads(install_launchd.render_plist(Path("/p/stock-desk"), "/u/uv", "/a:/b"))
    assert data["Label"] == "com.stockdesk.nightly"
    assert data["ProgramArguments"] == ["/u/uv", "run", "--project", "/p/stock-desk", "python",
                                        "/p/stock-desk/nightly.py"]
    assert data["StartCalendarInterval"] == [{"Hour": 0, "Minute": 0}, {"Hour": 10, "Minute": 0}]
    assert data["EnvironmentVariables"]["PATH"] == "/a:/b"
    assert data["StandardOutPath"] == "/p/stock-desk/data/logs/nightly.log"


@pytest.fixture
def fake_env(monkeypatch, tmp_path):
    monkeypatch.setattr(install_launchd, "ROOT", tmp_path)
    monkeypatch.setattr(install_launchd.shutil, "which",
                        lambda name: f"/fake/bin/{name}")
    monkeypatch.setattr(install_launchd.time, "strftime", lambda fmt: "EST")

    def boom(*a, **k):
        raise AssertionError("main() must not run launchctl or other subprocesses")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(os, "system", boom)
    return tmp_path


def test_main_writes_plist_and_prints_on_off_steps(fake_env, capsys):
    assert install_launchd.main() == 0
    out = fake_env / "launchd" / "com.stockdesk.nightly.plist"
    data = plistlib.loads(out.read_bytes())
    assert data["Label"] == "com.stockdesk.nightly"
    assert (fake_env / "data" / "logs").is_dir()
    printed = capsys.readouterr().out
    assert "bootstrap" in printed
    assert "rm ~/Library/LaunchAgents/com.stockdesk.nightly.plist" in printed
    assert "Note:" not in printed


def test_main_fails_cleanly_when_uv_or_claude_missing(fake_env, monkeypatch, capsys):
    monkeypatch.setattr(install_launchd.shutil, "which", lambda name: None)
    assert install_launchd.main() == 1
    assert not (fake_env / "launchd").exists()
    assert "Couldn't find" in capsys.readouterr().out


def test_main_warns_when_local_time_zone_is_not_eastern(fake_env, monkeypatch, capsys):
    monkeypatch.setattr(install_launchd.time, "strftime", lambda fmt: "PST")
    assert install_launchd.main() == 0
    assert ("Note: launchd runs at 12:00am and 10:00am in this Mac's local time zone (PST), "
            "not Eastern.") in capsys.readouterr().out
