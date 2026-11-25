import plistlib
from pathlib import Path

from scripts import install_launchd


def test_plist_runs_nightly_at_midnight_and_ten():
    data = plistlib.loads(install_launchd.render_plist(Path("/p/stock-desk"), "/u/uv", "/a:/b"))
    assert data["Label"] == "com.stockdesk.nightly"
    assert data["ProgramArguments"] == ["/u/uv", "run", "--project", "/p/stock-desk", "python",
                                        "/p/stock-desk/nightly.py"]
    assert data["StartCalendarInterval"] == [{"Hour": 0, "Minute": 0}, {"Hour": 10, "Minute": 0}]
    assert data["EnvironmentVariables"]["PATH"] == "/a:/b"
    assert data["StandardOutPath"] == "/p/stock-desk/data/logs/nightly.log"
