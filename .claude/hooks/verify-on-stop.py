#!/usr/bin/env python3
"""Claude Code Stop hook: after a code change, committed or not, run make check.
If checks fail, block once with the real failure output so the agent fixes the cause.

To notice commits, the hook remembers one commit in a file inside .git and compares HEAD with it.
The same script runs on UserPromptSubmit, only to remember where work starts in a new checkout."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile


def git(root: str, *args: str, check: bool = True) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        errors="replace",
        check=check,
    ).stdout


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
    status = git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    return [entry[3:] for entry in status.split("\0") if entry]  # drop the "XY " prefix


def resolve_commit(root: str, ref: str) -> str:
    """The commit id for ref, or "" if there is no such commit."""
    if not ref:
        return ""
    return git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}", check=False).strip()


def memory_file(root: str) -> str:
    # Inside .git, so it never shows up as a change. Each worktree gets its own.
    return os.path.join(root, git(root, "rev-parse", "--git-path", "verify-on-stop-head").strip())


def remembered_commit(root: str) -> str:
    try:
        with open(memory_file(root), encoding="utf-8") as f:
            return resolve_commit(root, f.read().strip())
    except FileNotFoundError:
        return ""


def remember_commit(root: str, commit: str) -> None:
    if commit:
        with open(memory_file(root), "w", encoding="utf-8") as f:
            f.write(commit + "\n")


def branch_point(root: str, head: str) -> str:
    """Where head left main. Used only if nothing was remembered before this turn."""
    for main in ("origin/main", "main"):
        if resolve_commit(root, main):
            return git(root, "merge-base", main, head, check=False).strip()
    return ""


def commits_need_check(root: str, base: str, head: str) -> bool:
    if not head:
        return False  # no commits yet
    if not base:
        return True  # nothing to compare with, so check once
    if base == head:
        return False
    diff = git(root, "diff", "--name-only", "-z", "--no-renames", base, head, "--")
    return any(needs_check(path) for path in diff.split("\0") if path)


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
    head = resolve_commit(root, "HEAD")

    if payload.get("hook_event_name") == "UserPromptSubmit":
        # Never overwrite: this event can also fire mid-turn, after the agent has committed.
        # Print nothing, because Claude Code adds this event's output to the prompt.
        if not remembered_commit(root):
            remember_commit(root, head)
        return

    base = remembered_commit(root)
    if head and not base:
        base = branch_point(root, head)
        remember_commit(root, base)  # keep it in case this check fails

    if not (any(needs_check(path) for path in changed_paths(root))
            or commits_need_check(root, base, head)):
        remember_commit(root, head)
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
        # head stays unremembered, so the next turn checks these commits again.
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
    else:
        remember_commit(root, head)


try:
    main()
except Exception as e:
    print(f"verify-on-stop: {e}", file=sys.stderr)  # a broken hook must not block the agent
