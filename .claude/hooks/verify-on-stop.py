#!/usr/bin/env python3
"""Stop hook for Claude Code and Cursor: after a code change, committed or not, run make check.
If checks fail, send the agent back once with the real failure output so it fixes the cause.

.claude/settings.json runs this script as is. .cursor/hooks.json runs it with --cursor.

To notice commits, the hook remembers one commit in a file inside .git and compares HEAD with it.
The same script runs when a prompt is sent, only to remember where work starts in a new checkout."""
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


def has_memory(root: str) -> bool:
    return os.path.exists(memory_file(root))


def remembered_commit(root: str) -> str:
    """The remembered commit, or "" if there is none or git no longer has it."""
    if not has_memory(root):
        return ""
    with open(memory_file(root), encoding="utf-8") as f:
        return resolve_commit(root, f.read().strip())


def remember_commit(root: str, commit: str) -> None:
    # An empty commit means "check on the next stop".
    with open(memory_file(root), "w", encoding="utf-8") as f:
        f.write(commit + "\n")


def commits_need_check(root: str, base: str, head: str) -> bool:
    if not head:
        return False  # no commits yet
    if not base:
        return True  # nothing to compare with, so check once
    if base == head:
        return False
    diff = git(root, "diff", "--name-only", "-z", "--no-renames", base, head, "--")
    return any(needs_check(path) for path in diff.split("\0") if path)


PROMPT_EVENTS = ("UserPromptSubmit", "beforeSubmitPrompt")  # Claude Code, Cursor


def from_cursor(payload: dict) -> bool:
    # Read the payload, not the environment: Claude Code started inside Cursor inherits Cursor's.
    return "cursor_version" in payload or "conversation_id" in payload


def missing_tool_answer(detail: str, cursor: bool) -> dict:
    # A tool is missing here; the agent can't fix that in application code.
    message = "make check could not finish, a tool is missing:\n" + detail[-300:]
    if cursor:
        # Cursor's stop hook can only send the agent back. stderr shows in its Hooks output.
        print(message, file=sys.stderr)
        return {}
    return {"systemMessage": message}


def block_answer(tail: str, cursor: bool) -> dict:
    reason = ("make check failed. Fix the cause without weakening checks. "
              "Rerun and paste the real output.\n\n" + tail)
    if cursor:
        return {"followup_message": reason}
    return {"decision": "block", "reason": reason}


def main(cursor: bool) -> dict:
    payload = json.load(sys.stdin)
    if not cursor and from_cursor(payload):
        return {}  # Cursor also runs Claude Code's hooks; .cursor/hooks.json already covers it
    if payload.get("stop_hook_active") or payload.get("loop_count"):
        return {}  # already sent back once
    if cursor and payload.get("status", "completed") != "completed":
        return {}  # the user stopped the agent, or it errored
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return {}  # non-interactive SDK runs; don't trap the caller

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    head = resolve_commit(root, "HEAD")

    if payload.get("hook_event_name") in PROMPT_EVENTS:
        # Never overwrite: this event can also fire mid-turn, after the agent has committed.
        # Print nothing for Claude Code, which adds this event's output to the prompt.
        if head and not has_memory(root):
            remember_commit(root, head)
        return {"continue": True} if cursor else {}

    base = remembered_commit(root)
    if not base:
        remember_commit(root, "")  # so the next prompt can't mark head as checked if this fails

    if not (any(needs_check(path) for path in changed_paths(root))
            or commits_need_check(root, base, head)):
        remember_commit(root, head)
        return {}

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
            return missing_tool_answer("make is not installed or not on PATH.", cursor)
        tool_missing = os.path.exists(missing_tool_file)

    tail = (result.stdout or "")[-2000:]
    if result.returncode == 127 or (result.returncode and tool_missing):
        return missing_tool_answer(tail, cursor)
    if result.returncode:
        # head stays unremembered, so the next turn checks these commits again.
        return block_answer(tail, cursor)
    remember_commit(root, head)
    return {}


cursor_mode = "--cursor" in sys.argv[1:]
try:
    answer = main(cursor_mode)
except Exception as e:
    print(f"verify-on-stop: {e}", file=sys.stderr)  # a broken hook must not block the agent
    answer = {}
if answer or cursor_mode:
    print(json.dumps(answer))  # Cursor expects JSON even when there is nothing to say
