"""Writes the launchd job file. Turning the schedule on is a separate step you approve."""
from __future__ import annotations

import plistlib
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABEL = "com.stockdesk.nightly"


def render_plist(project: Path, uv: str, path_env: str) -> bytes:
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [uv, "run", "--project", str(project), "python", str(project / "nightly.py")],
        "WorkingDirectory": str(project),
        "StartCalendarInterval": [{"Hour": 0, "Minute": 0}, {"Hour": 10, "Minute": 0}],
        "EnvironmentVariables": {"PATH": path_env},
        "StandardOutPath": str(project / "data" / "logs" / "nightly.log"),
        "StandardErrorPath": str(project / "data" / "logs" / "nightly.err.log"),
    })


def main() -> int:
    uv, claude = shutil.which("uv"), shutil.which("claude")
    if not uv or not claude:
        print("Couldn't find `uv` or `claude` on your PATH.")
        return 1
    dirs = [str(Path(claude).parent), str(Path(uv).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    path_env = ":".join(dict.fromkeys(dirs))
    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    out = ROOT / "launchd" / f"{LABEL}.plist"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(render_plist(ROOT, uv, path_env))
    print(f"Wrote {out}\n")
    tz = time.strftime("%Z")
    if tz not in {"EST", "EDT"}:
        print(f"Note: launchd runs at 12:00am and 10:00am in this Mac's local time zone ({tz}), not Eastern.\n")
    print("To turn the schedule on:")
    print(f"  cp {out} ~/Library/LaunchAgents/")
    print(f"  launchctl bootout gui/$(id -u)/{LABEL} 2>/dev/null; "
          f"launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/{LABEL}.plist\n")
    print("To turn it off:")
    print(f"  launchctl bootout gui/$(id -u)/{LABEL}")
    print(f"  rm ~/Library/LaunchAgents/{LABEL}.plist")
    return 0


if __name__ == "__main__":
    sys.exit(main())
