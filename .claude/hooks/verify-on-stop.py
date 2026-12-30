#!/usr/bin/env python3
"""Claude Code Stop hook: after a code change, run make check.
If checks fail, block once with the real failure output so the agent fixes the cause."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile


def needs_check(path: str) -> bool:
    """Everything counts except docs, so new data, assets and config files are covered too."""
    if path.startswith("tests/"):
        return True  # test fixtures can be any file type
    if path.endswith(".md"):
        return False
    if path.startswith("docs/") and not path.endswith((".py", ".pyi")):
        return False  # pyright still checks Python files under docs/
    return True


def changed_paths(root: str) -> list[str]:
    # -z keeps unusual filenames unquoted. --no-renames lists both the old and new path.
    status = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"],
        cwd=root,
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout
    return [entry[3:] for entry in status.split("\0") if entry]  # drop the "XY " prefix


def report_missing_tool(detail: str) -> None:
    # A tool is missing here; the agent can't fix that in application code.
    print(
        json.dumps(
            {"systemMessage": "make check could not finish, a tool is missing:\n" + detail[-300:]}
        )
    )


def main() -> None:
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return  # already sent back once
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return  # non-interactive SDK runs; don't trap the caller

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if not any(needs_check(path) for path in changed_paths(root)):
        return

    with tempfile.TemporaryDirectory() as tmp:
        # make hides scripts/check.sh's exit 127 behind exit 2, so the script leaves a note here.
        missing_tool_file = os.path.join(tmp, "missing-tool")
        try:
            result = subprocess.run(
                ["make", "check"],
                cwd=root,
                env={**os.environ, "CHECK_MISSING_TOOL_FILE": missing_tool_file},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                check=False,
            )
        except FileNotFoundError:
            report_missing_tool("make is not installed or not on PATH.")
            return
        missing_tool = ""
        if os.path.exists(missing_tool_file):
            with open(missing_tool_file, encoding="utf-8") as f:
                missing_tool = f.read().strip()

    tail = (result.stdout or "")[-2000:]
    if result.returncode == 127 or (result.returncode and missing_tool):
        report_missing_tool(missing_tool or tail)
    elif result.returncode:
        print(
            json.dumps(
                {
                    "decision": "block",
                    "reason": (
                        "make check failed. Fix the cause without weakening checks. "
                        "Rerun and paste the real output.\n\n" + tail
                    ),
                }
            )
        )


try:
    main()
except Exception as e:
    print(f"verify-on-stop: {e}", file=sys.stderr)  # a broken hook must not block the agent
