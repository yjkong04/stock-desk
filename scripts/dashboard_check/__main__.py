"""Commands for checking the dashboard in a browser. Everything runs on a throwaway copy."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts.dashboard_check import sandbox

REPO = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.dashboard_check", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("run", "start a copy, run the routine checks, and stop it"),
                       ("start", "start a copy and leave it open, to use by hand"),
                       ("copy", "only copy the code, for planting a bug in")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--source", type=Path, default=REPO, help="the code to check (default: this folder)")
    stop = commands.add_parser("stop", help="stop a copy and delete it, except its evidence folder")
    stop.add_argument("home", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "stop":
            evidence = sandbox.load(args.home).evidence
            sandbox.stop(args.home)
            if evidence.is_dir():
                print(f"evidence kept in: {evidence}")
            return 0
        if args.command == "copy":
            print(sandbox.copy_app(args.source).app)
            return 0
        print(f"checking: {sandbox.describe_version(args.source)}", flush=True)
        box = sandbox.start(args.source)
        if args.command == "start":
            box.evidence.mkdir()
            print(f"url: {box.url}\nfolder: {box.home}\nfacts: {box.home / 'FACTS.md'}\nevidence: {box.evidence}\n"
                  f"stop with: python -m scripts.dashboard_check stop {box.home}")
            return 0
        from scripts.dashboard_check import checks  # needs Playwright; the other commands don't
        try:
            report = checks.run(box, box.home / "screenshots")
        finally:
            sandbox.stop(box.home, keep_files=True)
        print(checks.markdown(report) + f"\nScreenshots and server log: {box.home}")
        return 1 if report.failures else 0
    except (sandbox.SandboxError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
