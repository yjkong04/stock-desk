"""Writes the launchd job file. Turning the schedule on is a separate step you approve."""
from __future__ import annotations

import plistlib
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABEL = "com.stockdesk.nightly"
UNIVERSE_PRICE_LABEL = "com.stockdesk.universe-price"
UNIVERSE_FUNDAMENTALS_LABEL = "com.stockdesk.universe-fundamentals"


def _render_job_plist(
    project: Path,
    uv: str,
    path_env: str,
    label: str,
    script: str,
    extra_args: list[str],
    calendar_interval: list[dict],
    log_stem: str,
) -> bytes:
    return plistlib.dumps({
        "Label": label,
        "ProgramArguments": [uv, "run", "--project", str(project), "python",
                              str(project / script), *extra_args],
        "WorkingDirectory": str(project),
        "StartCalendarInterval": calendar_interval,
        "EnvironmentVariables": {"PATH": path_env},
        "StandardOutPath": str(project / "data" / "logs" / f"{log_stem}.log"),
        "StandardErrorPath": str(project / "data" / "logs" / f"{log_stem}.err.log"),
    })


def render_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(
        project, uv, path_env,
        label=LABEL,
        script="nightly.py",
        extra_args=[],
        calendar_interval=[{"Hour": 0, "Minute": 0}, {"Hour": 10, "Minute": 0}],
        log_stem="nightly",
    )


def render_universe_price_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(
        project, uv, path_env,
        label=UNIVERSE_PRICE_LABEL,
        script="universe_refresh.py",
        extra_args=["--kind", "price"],
        calendar_interval=[{"Hour": 1, "Minute": 0}],
        log_stem="universe-price",
    )


def render_universe_fundamentals_plist(project: Path, uv: str, path_env: str) -> bytes:
    return _render_job_plist(
        project, uv, path_env,
        label=UNIVERSE_FUNDAMENTALS_LABEL,
        script="universe_refresh.py",
        extra_args=["--kind", "fundamentals"],
        calendar_interval=[{"Weekday": 0, "Hour": 2, "Minute": 0}],
        log_stem="universe-fundamentals",
    )


def main() -> int:
    uv, claude = shutil.which("uv"), shutil.which("claude")
    if not uv or not claude:
        print("Couldn't find `uv` or `claude` on your PATH.")
        return 1
    dirs = [str(Path(claude).parent), str(Path(uv).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    path_env = ":".join(dict.fromkeys(dirs))
    (ROOT / "data" / "logs").mkdir(parents=True, exist_ok=True)
    launchd_dir = ROOT / "launchd"
    launchd_dir.mkdir(exist_ok=True)

    jobs = [
        (LABEL, render_plist(ROOT, uv, path_env)),
        (UNIVERSE_PRICE_LABEL, render_universe_price_plist(ROOT, uv, path_env)),
        (UNIVERSE_FUNDAMENTALS_LABEL, render_universe_fundamentals_plist(ROOT, uv, path_env)),
    ]
    for label, plist_bytes in jobs:
        out = launchd_dir / f"{label}.plist"
        out.write_bytes(plist_bytes)
        print(f"Wrote {out}\n")

    tz = time.strftime("%Z")
    if tz not in {"EST", "EDT"}:
        print(f"Note: launchd runs at 12:00am and 10:00am in this Mac's local time zone ({tz}), not Eastern.\n")

    for label, _ in jobs:
        out = launchd_dir / f"{label}.plist"
        print(f"To turn on {label}:")
        print(f"  cp {out} ~/Library/LaunchAgents/")
        print(f"  launchctl bootout gui/$(id -u)/{label} 2>/dev/null; "
              f"launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/{label}.plist\n")
        print(f"To turn off {label}:")
        print(f"  launchctl bootout gui/$(id -u)/{label}")
        print(f"  rm ~/Library/LaunchAgents/{label}.plist\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
