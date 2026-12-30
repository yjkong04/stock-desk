#!/usr/bin/env python3
"""Claude Code Stop hook: after a code change, run make check.
If checks fail, block once with the real failure output so the agent fixes the cause."""
from __future__ import annotations

import json
import os
import subprocess
import sys

# Paths that affect runtime behavior, types, or tests. Docs/skills-only edits skip the gate.
CODE = [
    "desk",
    "tests",
    "scripts",
    "app.py",
    "nightly.py",
    "universe_refresh.py",
    "run-dashboard.sh",
    "pyproject.toml",
    "uv.lock",
    "Makefile",
    ".github",
    ".claude/hooks",
    ".claude/settings.json",
    ".streamlit",
]


def main() -> None:
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return  # already sent back once
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return  # non-interactive SDK runs; don't trap the caller

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    changed = subprocess.run(
        ["git", "status", "--porcelain", "--", *CODE],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if not changed:
        return

    result = subprocess.run(
        ["make", "check"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    tail = (result.stdout or "")[-2000:]
    if result.returncode == 127:
        # A tool is missing here; the agent can't fix that in application code.
        print(
            json.dumps(
                {
                    "systemMessage": "make check could not finish, a tool is missing:\n"
                    + tail[-300:]
                }
            )
        )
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
