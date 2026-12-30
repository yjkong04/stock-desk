"""The pre-push hook for Claude Code and Cursor, run in a throwaway git repository."""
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

    def run(self, stdin: str, *args: str) -> subprocess.CompletedProcess[str]:
        result = subprocess.run([sys.executable, str(self.hook_path), *args], input=stdin, env=self.env,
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
    for command in ("git push", "git push -u origin main", "git push origin HEAD:refs/heads/other",
                    "git push origin --delete old", 'git push -u origin "$(git branch --show-current)"',
                    "git checkout -b next && git push -u origin next", "git push && git commit -m later"):
        assert repo.refusal(command) == "", command
    repo.commit()
    assert "make ci" in repo.refusal("git push")


def test_blocks_pushing_a_commit_other_than_the_verified_one(repo):
    repo.git("checkout", "-q", "-b", "other")
    repo.commit()
    repo.git("checkout", "-q", "main")
    repo.mark_passed()
    assert "git commit" in repo.refusal("git add -A && git commit -m wip && git push")
    assert "git switch" in repo.refusal("git switch other; git push")
    assert "`other`" in repo.refusal("git push origin other")
    assert "`other`" in repo.refusal("git push origin +other:main")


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


def test_judges_the_checkout_the_push_runs_in(repo, tmp_path):
    linked = tmp_path / "linked"
    repo.git("worktree", "add", "-q", "-b", "side", str(linked))
    repo.commit(cwd=linked)
    repo.mark_passed()
    assert repo.refusal("git push", cwd=linked)
    assert repo.refusal(f"cd {linked} && git push")
    assert repo.refusal("git -C ../linked push")
    repo.mark_passed(cwd=linked)
    assert repo.refusal("git push", cwd=linked) == ""
    assert repo.refusal("git push", cwd=tmp_path) == ""  # outside any repository: use the project


def test_malformed_or_unrelated_input_never_blocks(repo):
    for stdin in [
        "", "not json", "[]", '{"tool_input": "git push"}', '{"tool_input": {"command": 7}}',
        '{"tool_name": "Write", "tool_input": {"command": "git push"}}',
    ]:
        assert repo.run(stdin).stdout == "", stdin
    assert json.loads(repo.run("not json", "--cursor").stdout) == {"permission": "allow"}


def test_cursor_gets_its_own_answer_once(repo):
    payload = {"hook_event_name": "beforeShellExecution", "conversation_id": "c1", "cursor_version": "1.0",
               "command": "git push", "cwd": ""}
    answer = json.loads(repo.run(json.dumps(payload), "--cursor").stdout)
    assert answer["permission"] == "deny" and "make ci" in answer["agent_message"]
    imported = {**payload, "tool_name": "Shell", "tool_input": {"command": "git push"}}
    assert repo.run(json.dumps(imported)).stdout == ""
    repo.mark_passed()
    assert json.loads(repo.run(json.dumps(payload), "--cursor").stdout) == {"permission": "allow"}


def test_both_hook_configs_point_at_this_script():
    claude = json.loads((ROOT / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"][0]
    assert claude["matcher"] == "Bash"
    assert claude["hooks"][0]["command"].endswith("/.claude/hooks/ci-before-push.py")
    cursor = json.loads((ROOT / ".cursor" / "hooks.json").read_text())["hooks"]["beforeShellExecution"][0]
    assert cursor["command"] == ".claude/hooks/ci-before-push.py --cursor"
    assert os.access(HOOK, os.X_OK)
