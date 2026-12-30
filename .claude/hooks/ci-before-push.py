#!/usr/bin/env python3
"""Pre-push hook for Claude Code: refuse `git push` until `make ci` has passed on HEAD.

.claude/settings.json runs this script before every Bash command. The Cursor desktop app also runs
it from there. scripts/ci.sh writes the commit that passed to .git/ci-passed.

The hook sees a command before it runs, so it also refuses `git commit ... && git push`: the commit
would be pushed without ever being checked. Malformed input never blocks anything.

This is a guardrail for ordinary agent work. It compares HEAD of the session's checkout with the
record and doesn't try to work out which other checkout or branch an unusual command would push."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SHELL_TOOLS = ("Bash", "Shell")  # Claude Code, and Cursor when it imports this hook

# Words that can stand in front of the real command.
PREFIXES = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "}", "time"}
# Programs that run the rest of their arguments as a command, with the options that take a value.
WRAPPERS = {
    "command": set(), "builtin": set(), "exec": {"-a"}, "nohup": set(), "noglob": set(),
    "env": {"-u", "-C", "--unset", "--chdir"}, "nice": {"-n"}, "caffeinate": {"-t", "-w"},
    "sudo": {"-u", "-g", "-C", "-h"}, "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "gtimeout": {"-s", "-k"}, "xargs": {"-I", "-n", "-P", "-L", "-d"},
}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                          "--super-prefix", "--attr-source"}
# git commands that can move HEAD before a later push in the same command line.
MOVES_HEAD = {"commit", "merge", "rebase", "pull", "cherry-pick", "revert", "am", "update-ref",
              "switch", "checkout", "reset"}

HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2")
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")


# --- Reading a shell command -------------------------------------------------------------------

def closing_paren(text: str, start: int) -> int:
    """Index of the `)` that closes the `(` just before start, or len(text)."""
    depth, i, quote = 1, start, ""
    pending: list[tuple[str, bool]] = []
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            m = HEREDOC.match(text, i)
            if m:
                pending.append((m.group(3), bool(m.group(1))))
                i = m.end()
                continue
        elif c == "\n" and pending:
            i = skip_heredocs(text, i + 1, pending)[0]
            pending = []
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text)


def skip_heredocs(text: str, start: int, pending: list[tuple[str, bool]]) -> tuple[int, list[str]]:
    """Read the bodies of the heredocs opened on the line before start."""
    bodies, i = [], start
    for delimiter, strip_tabs in pending:
        lines = []
        while i < len(text):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            line = text[i:end]
            i = end + 1
            if (line.lstrip("\t") if strip_tabs else line).rstrip("\r") == delimiter:
                break
            lines.append(line)
        bodies.append("\n".join(lines))
    return min(i, len(text)), bodies


class Command:
    """One simple command, such as `git push origin main`, and any heredoc fed to it."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.heredocs: list[str] = []


def tokenize(text: str) -> list[Command]:
    """Split a command line into simple commands, with quotes removed. Commands inside $(...) and
    backticks come before the command that uses them. Raises ValueError on an unclosed quote."""
    commands: list[Command] = []
    current = Command()
    word: list[str] | None = None
    pending: list[tuple[str, bool]] = []
    owners: list[Command] = []
    drop_next = False  # the next word is a redirection target

    def add(chars: str) -> None:
        nonlocal word
        if word is None:
            word = []
        word.append(chars)

    def end_word() -> None:
        nonlocal word, drop_next
        if word is not None:
            if drop_next:
                drop_next = False
            else:
                current.words.append("".join(word))
            word = None

    def end_command() -> None:
        nonlocal current, drop_next
        end_word()
        drop_next = False
        if current.words or current in owners:
            commands.append(current)
        current = Command()

    def substitution(i: int) -> int:
        """Consume a $(...) or `...` at i and return the index after it."""
        if text[i] == "`":
            end = text.find("`", i + 1)
            if end < 0:
                raise ValueError("unclosed backtick")
            inner = text[i + 1:end]
        else:
            end = closing_paren(text, i + 2)
            inner = text[i + 2:end]
        if not text.startswith("$((", i):
            commands.extend(tokenize(inner))
        add(text[i:end + 1])  # kept as written, so it is never mistaken for a real path or ref
        return end + 1

    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            if text[i + 1:i + 2] != "\n":
                add(text[i + 1:i + 2])
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise ValueError("unclosed quote")
            add(text[i + 1:end])
            i = end + 1
        elif c == '"':
            add("")
            i += 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\" and text[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                    add(text[i + 1].strip("\n"))
                    i += 2
                elif text[i] == "`" or text.startswith("$(", i):
                    i = substitution(i)
                else:
                    add(text[i])
                    i += 1
            if i >= len(text):
                raise ValueError("unclosed quote")
            i += 1
        elif c == "`" or text.startswith("$(", i):
            i = substitution(i)
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif c in " \t\r":
            end_word()
            i += 1
        elif c == "\n":
            end_command()
            i += 1
            if pending:
                i, bodies = skip_heredocs(text, i, pending)
                for owner, body in zip(owners, bodies):
                    owner.heredocs.append(body)
                pending, owners = [], []
        elif c in "<>" or text.startswith("&>", i):
            if word is not None and "".join(word).isdigit():
                word = None  # the 2 in 2>&1
            end_word()
            m = HEREDOC.match(text, i) if not text.startswith("<<<", i) else None
            if m:
                pending.append((m.group(3), bool(m.group(1))))
                owners.append(current)
                i = m.end()
                continue
            i += 1
            while i < len(text) and text[i] in "<>&|":
                i += 1
            drop_next = True
        elif c in ";&|()":
            end_command()
            i += 1
        else:
            add(c)
            i += 1
    end_command()
    return commands


# --- Finding pushes ----------------------------------------------------------------------------

def unwrap(words: list[str]) -> list[str]:
    """Drop leading assignments, keywords and wrappers such as `env` or `timeout 60`."""
    i = 0
    while i < len(words):
        name = os.path.basename(words[i])
        if words[i] in PREFIXES or ASSIGNMENT.match(words[i]):
            i += 1
        elif name in WRAPPERS:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in WRAPPERS[name] else 1
            if name in ("timeout", "gtimeout"):
                i += 1  # the duration
        else:
            break
    return words[i:]


def git_subcommand(args: list[str]) -> str:
    """The subcommand in the words after `git`, skipping options such as `-C dir`."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_OPTIONS_WITH_VALUE else 1
    return args[i] if i < len(args) else ""


def nested_scripts(name: str, args: list[str], heredocs: list[str]) -> list[str]:
    """Command text that `eval` or a shell such as `bash -c` will run."""
    if name == "eval":
        return [" ".join(args)]
    if name not in SHELLS:
        return []
    for n, arg in enumerate(args[:-1]):
        if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", arg):
            return [*heredocs, args[n + 1]]
    return heredocs


def git_subcommands(text: str) -> list[str]:
    """Every git subcommand in a command line, in the order they run."""
    found: list[str] = []
    for command in tokenize(text):
        words = unwrap(command.words)
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        if name == "git":
            found.append(git_subcommand(args))
        for script in nested_scripts(name, args, command.heredocs):
            found += git_subcommands(script)
    return found


def subcommands_in(text: str) -> list[str]:
    if "push" not in text:
        return []
    try:
        return git_subcommands(text)
    except (ValueError, RecursionError):
        # Unreadable quoting. Fall back to a plain search so an odd command can't slip through.
        return ["push"] if re.search(r"\bgit\b[^\n;&|]*\bpush\b", text) else []


# --- Deciding ----------------------------------------------------------------------------------

def git(cwd: str, *args: str) -> str:
    """Output of a git command, or "" if it fails."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True,
                            errors="replace", timeout=5)
    return result.stdout.strip() if result.returncode == 0 else ""


def passed_commit(cwd: str, path: str) -> str:
    try:
        with open(os.path.join(cwd, path), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def refusal(subcommands: list[str], cwd: str) -> str:
    """Why this command must wait, or "" if it may go ahead."""
    if "push" not in subcommands:
        return ""
    record = git(cwd, "rev-parse", "--git-path", "ci-passed")
    if not record:  # not inside a repository
        cwd = PROJECT
        record = git(cwd, "rev-parse", "--git-path", "ci-passed")
        if not record:
            return ""
    last_push = len(subcommands) - 1 - subcommands[::-1].index("push")
    for earlier in subcommands[:last_push]:
        if earlier in MOVES_HEAD:
            return (f"Push blocked: `git {earlier}` earlier in this command can change HEAD, and the "
                    "new commit would be pushed unchecked. Run it on its own, then run `make ci`, then push.")
    head = git(cwd, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if not head or passed_commit(cwd, record) != head:
        return (f"Push blocked: commit {head[:12] or 'HEAD'} has not passed `make ci`. "
                "Run `make ci` first, as a separate command, then push again.")
    return ""


def main() -> str:
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if not isinstance(payload, dict):
        return ""
    if payload.get("tool_name", "Bash") not in SHELL_TOOLS:
        return ""
    tool_input = payload.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    command = tool_input.get("command")
    if not isinstance(command, str):
        return ""
    cwd = tool_input.get("working_directory") or payload.get("cwd")
    cwd = os.path.join(PROJECT, cwd) if isinstance(cwd, str) and cwd else PROJECT
    if not os.path.isdir(cwd):
        cwd = PROJECT
    return refusal(subcommands_in(command), cwd)


def answer(reason: str) -> dict:
    if not reason:
        # No opinion, so the usual permission rules still apply. Never answer "allow": that would
        # skip the user's approval prompt.
        return {}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


if __name__ == "__main__":
    try:
        reason = main()
    except Exception as e:
        print(f"ci-before-push: {e}", file=sys.stderr)  # a broken hook must not block the agent
        reason = ""
    output = answer(reason)
    if output:
        print(json.dumps(output))
