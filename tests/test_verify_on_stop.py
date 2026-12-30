"""The Claude Code Stop hook, run in a throwaway git repository with a fake `make`."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "verify-on-stop.py"

# Records each run, then fails or passes depending on a file outside the repository.
FAKE_MAKE = """#!/bin/sh
echo run >> "$FAKE_DIR/runs"
if [ -f "$FAKE_DIR/fail" ]; then echo "1 failed"; exit 2; fi
"""


class Repo:
    def __init__(self, tmp_path: Path):
        self.root = tmp_path / "repo"
        self.fake = tmp_path / "fake"
        self.fake.mkdir()
        (self.root / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(HOOK, self.root / ".claude" / "hooks" / HOOK.name)
        make = self.fake / "make"
        make.write_text(FAKE_MAKE)
        make.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k != "CLAUDE_CODE_ENTRYPOINT"}
        self.env.update(PATH=f"{self.fake}{os.pathsep}{os.environ['PATH']}", FAKE_DIR=str(self.fake),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        self.git("init", "-q", "-b", "main")
        self.commit("app.py", "x = 1\n")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name: str, text: str) -> None:
        (self.root / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"change {name}")

    def hook(self, **payload) -> dict:
        result = subprocess.run([sys.executable, str(self.root / ".claude" / "hooks" / HOOK.name)],
                                input=json.dumps(payload), env=self.env, check=True,
                                capture_output=True, text=True)
        assert result.stderr == ""
        return json.loads(result.stdout) if result.stdout else {}

    def start_turn(self) -> None:
        assert self.hook(hook_event_name="UserPromptSubmit") == {}

    def stop(self, active: bool = False) -> dict:
        return self.hook(hook_event_name="Stop", stop_hook_active=active)

    def runs(self) -> int:
        log = self.fake / "runs"
        return len(log.read_text().splitlines()) if log.exists() else 0


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_no_changes_and_docs_only_changes_skip_the_check(repo):
    repo.start_turn()
    assert repo.stop() == {}
    repo.commit("README.md", "committed docs\n")
    (repo.root / "NOTES.md").write_text("uncommitted docs\n")
    assert repo.stop() == {}
    assert repo.runs() == 0


def test_uncommitted_code_change_runs_the_check(repo):
    repo.start_turn()
    (repo.root / "app.py").write_text("x = 2\n")
    repo.stop()
    assert repo.runs() == 1


def test_commit_on_main_is_checked_once(repo):
    repo.start_turn()
    repo.commit("app.py", "x = 2\n")
    repo.start_turn()  # a prompt event mid-turn must not forget where the turn started
    assert repo.stop() == {}
    assert repo.runs() == 1
    repo.start_turn()
    repo.stop()
    assert repo.runs() == 1


def test_failing_commit_blocks_and_is_checked_again_next_turn(repo):
    repo.start_turn()
    repo.commit("app.py", "x = 2\n")
    (repo.fake / "fail").touch()
    answer = repo.stop()
    assert answer["decision"] == "block" and "1 failed" in answer["reason"]
    assert repo.stop(active=True) == {}
    assert repo.runs() == 1
    repo.start_turn()
    assert repo.stop()["decision"] == "block"
    assert repo.runs() == 2


def test_commit_is_checked_when_nothing_was_remembered(repo):
    repo.commit("app.py", "x = 2\n")
    (repo.fake / "fail").touch()
    assert repo.stop()["decision"] == "block"
    repo.start_turn()
    assert repo.stop()["decision"] == "block"
    (repo.fake / "fail").unlink()
    assert repo.stop() == {}
    assert repo.runs() == 3
    repo.stop()
    assert repo.runs() == 3
