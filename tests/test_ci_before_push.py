"""The pre-push hook for Claude Code, run in a throwaway git repository."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "ci-before-push.py"


class Repo:
    def __init__(self, tmp_path: Path):
        self.root = tmp_path / "repo"
        self.hook_path = self.root / ".claude" / "hooks" / HOOK.name
        self.hook_path.parent.mkdir(parents=True)
        shutil.copy(HOOK, self.hook_path)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        self.git("init", "-q", "-b", "main")
        self.head = self.commit()

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, cwd: Path | None = None) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", "change", cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def mark_passed(self, cwd: Path | None = None) -> None:
        record = (cwd or self.root) / self.git("rev-parse", "--git-path", "ci-passed", cwd=cwd)
        record.write_text(self.git("rev-parse", "HEAD", cwd=cwd) + "\n")

    def run(self, stdin: str) -> subprocess.CompletedProcess[str]:
        result = subprocess.run([sys.executable, str(self.hook_path)], input=stdin, env=self.env,
                                capture_output=True, text=True)
        assert result.returncode == 0
        return result

    def refusal(self, command: str, cwd: Path | None = None) -> str:
        """The reason Claude Code is given for blocking command, or "" if it may run."""
        result = self.run(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                      "cwd": str(cwd or self.root), "tool_input": {"command": command}}))
        assert result.stderr == ""
        if not result.stdout:
            return ""
        output = json.loads(result.stdout)["hookSpecificOutput"]
        assert output["hookEventName"] == "PreToolUse" and output["permissionDecision"] == "deny"
        return output["permissionDecisionReason"]


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_blocks_an_unverified_push(repo):
    for command in [
        "git push",
        "git -C . -c push.default=current --no-pager push origin HEAD",
        "GIT_TERMINAL_PROMPT=0 timeout 60 /usr/bin/git push 2>&1 | tail -5",
        "make ci && git push",
        "git status\ngit push",
        "(cd .claude && git push)",
        "bash -lc 'git push origin main'",
        'echo "$(git push 2>&1)"',
        "bash <<EOF\ngit push\nEOF",
        "cat <<EOF >notes.txt\nit's done\nEOF\ngit push",
        "if true; then git push; fi",
    ]:
        assert "make ci" in repo.refusal(command), command


def test_allows_a_push_only_while_head_is_the_verified_commit(repo):
    repo.mark_passed()
    for command in ("git push", "git push -u origin main", "git fetch && git push", "git push && git commit -m x"):
        assert repo.refusal(command) == "", command
    repo.commit()
    assert "make ci" in repo.refusal("git push")


def test_blocks_a_push_after_head_may_have_moved_in_the_same_command(repo):
    repo.mark_passed()
    for command, mover in [("git add -A && git commit -m wip && git push", "commit"),
                           ("git switch -- other; git push", "switch"),
                           ("bash -c 'git commit -am wip' && git push", "commit"),
                           ("eval git pull; git push", "pull"),
                           ('echo "$(git rebase main)"; git push', "rebase")]:
        assert f"`git {mover}`" in repo.refusal(command), command


def test_ignores_other_commands(repo):
    for command in [
        "ls -la",
        "git status && git log --oneline -5",
        "git stash push -m wip",
        'echo "remember to git push"',
        "git commit -m 'fix: handle push; git push later'",
        "git commit -m \"$(cat <<'EOF'\nfix: don't (break\ngit push\nEOF\n)\"",
        "cat > notes.md <<EOF\ngit push origin main\nEOF",
        "make ci  # before git push",
    ]:
        assert repo.refusal(command) == "", command


def test_judges_the_checkout_the_session_is_in(repo, tmp_path):
    linked = tmp_path / "linked"
    repo.git("worktree", "add", "-q", "-b", "side", str(linked))
    repo.commit(cwd=linked)
    repo.mark_passed()
    assert repo.refusal("git push", cwd=linked)
    repo.mark_passed(cwd=linked)
    assert repo.refusal("git push", cwd=linked) == ""
    assert repo.refusal("git push", cwd=tmp_path) == ""  # outside any repository: use the project


def test_malformed_or_unrelated_input_never_blocks(repo):
    for stdin in [
        "", "not json", "[]", '{"tool_input": "git push"}', '{"tool_input": {"command": 7}}',
        '{"tool_name": "Write", "tool_input": {"command": "git push"}}',
    ]:
        assert repo.run(stdin).stdout == "", stdin


def test_cursor_importing_the_hook_gets_the_same_answers(repo):
    payload = json.dumps({"hook_event_name": "preToolUse", "conversation_id": "c1", "cursor_version": "1.0",
                          "tool_name": "Shell", "cwd": "",
                          "tool_input": {"command": "git push", "working_directory": str(repo.root)}})
    assert json.loads(repo.run(payload).stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    repo.mark_passed()
    assert repo.run(payload).stdout == ""


def test_hook_config_points_at_this_script():
    claude = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"][0]
    assert claude["matcher"] == "Bash"
    assert claude["hooks"][0]["command"].endswith("/.claude/hooks/ci-before-push.py")
    assert os.access(HOOK, os.X_OK)
