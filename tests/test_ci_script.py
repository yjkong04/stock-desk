"""scripts/ci.sh, run in a throwaway git repository with a fake scripts/check.sh."""
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Records what the check saw, outside the repository, then passes, fails or waits.
FAKE_CHECK = """#!/bin/sh
{
    pwd
    git rev-parse HEAD
    cat app.py
    git status --porcelain --ignored
    ls -A
    echo "args=$* pytest=${PYTEST_ADDOPTS:-} pythonpath=${PYTHONPATH:-}"
} >"$FAKE_DIR/seen"
echo run >>"$FAKE_DIR/runs"
touch leftover-from-check
if [ -f "$FAKE_DIR/wait" ]; then touch "$FAKE_DIR/waiting"; sleep 30; fi
if [ -f "$FAKE_DIR/fail" ]; then echo "1 failed"; exit 3; fi
"""


class Repo:
    def __init__(self, tmp_path: Path):
        self.root = tmp_path / "repo"
        self.fake = tmp_path / "fake"
        self.tmp = tmp_path / "tmp"
        for folder in (self.root / "scripts", self.fake, self.tmp):
            folder.mkdir(parents=True)
        shutil.copy(ROOT / "scripts" / "ci.sh", self.root / "scripts" / "ci.sh")
        self.write("scripts/check.sh", FAKE_CHECK, mode=0o755)
        self.write("app.py", "x = 1\n")
        self.write(".gitignore", ".env\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(PATH=f"{self.fake}{os.pathsep}{os.environ['PATH']}", FAKE_DIR=str(self.fake),
                        TMPDIR=str(self.tmp), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        self.git("init", "-q", "-b", "main")
        self.head = self.commit()

    def write(self, name: str, text: str, mode: int = 0o644) -> None:
        (self.root / name).write_text(text)
        (self.root / name).chmod(mode)

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, cwd: Path | None = None) -> str:
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-q", "--allow-empty", "-m", "change", cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def ci(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["./scripts/ci.sh", *args], cwd=cwd or self.root, env=self.env,
                              capture_output=True, text=True)

    def passed(self) -> str:
        record = self.root / ".git" / "ci-passed"
        return record.read_text().strip() if record.exists() else ""

    def seen(self) -> list[str]:
        return (self.fake / "seen").read_text().splitlines()

    def runs(self) -> int:
        log = self.fake / "runs"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def assert_cleaned_up(self, worktrees: int = 1) -> None:
        assert len(self.git("worktree", "list").splitlines()) == worktrees
        assert list(self.tmp.iterdir()) == []


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_checks_the_exact_commit_in_a_clean_worktree(repo):
    repo.write("app.py", "x = 'uncommitted'\n")
    repo.write("untracked.py", "")
    repo.write(".env", "FRED_API_KEY=secret\n")
    repo.env.update(PYTEST_ADDOPTS="-k nothing", PYTHONPATH=str(repo.root))

    result = repo.ci()

    assert result.returncode == 0, result.stderr
    where, commit, content, *rest = repo.seen()
    assert Path(where) != repo.root.resolve() and not Path(where).exists()
    assert (commit, content) == (repo.head, "x = 1")
    assert sorted(rest) == sorted([".git", ".gitignore", "app.py", "scripts", "args= pytest= pythonpath="])
    assert "uncommitted changes are ignored" in result.stderr
    assert (repo.root / "app.py").read_text() == "x = 'uncommitted'\n"
    repo.assert_cleaned_up()


def test_records_the_passing_commit_and_skips_it_next_time(repo):
    assert repo.ci().returncode == 0
    assert repo.passed() == repo.head
    again = repo.ci()
    assert again.returncode == 0 and "already passed" in again.stdout
    assert repo.runs() == 1

    newer = repo.commit()
    assert repo.ci().returncode == 0
    assert repo.passed() == newer and repo.runs() == 2


def test_failure_records_nothing_and_cleans_up(repo):
    (repo.fake / "fail").touch()
    assert repo.ci().returncode == 3
    assert repo.passed() == ""
    repo.assert_cleaned_up()


def test_interruption_records_nothing_and_cleans_up(repo):
    (repo.fake / "wait").touch()
    process = subprocess.Popen(["./scripts/ci.sh"], cwd=repo.root, env=repo.env, start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 10
    while not (repo.fake / "waiting").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    os.killpg(process.pid, signal.SIGTERM)
    assert process.wait(timeout=10) != 0
    assert repo.passed() == ""
    repo.assert_cleaned_up()


def test_refuses_arguments_that_would_narrow_the_check(repo):
    assert repo.ci("-k", "one_test").returncode == 2
    assert repo.runs() == 0 and repo.passed() == ""


def test_refuses_a_committed_env_file(repo):
    repo.write(".env", "FRED_API_KEY=secret\n")
    repo.git("add", "-f", ".env")
    repo.commit()
    result = repo.ci()
    assert result.returncode == 1 and ".env is committed" in result.stderr
    assert repo.runs() == 0 and repo.passed() == ""
    repo.assert_cleaned_up()


def test_builds_the_env_from_the_committed_lockfile(repo):
    uv = repo.fake / "uv"
    uv.write_text('#!/bin/sh\necho "$PWD $* ${UV_PROJECT_ENVIRONMENT:-own-env}" >"$FAKE_DIR/uv-call"\n'
                  '[ ! -f "$FAKE_DIR/uv-fail" ]\n')
    uv.chmod(0o755)
    repo.write("uv.lock", "")
    repo.commit()
    repo.env["UV_PROJECT_ENVIRONMENT"] = str(repo.root / ".venv")

    (repo.fake / "uv-fail").touch()
    assert repo.ci().returncode != 0
    assert repo.runs() == 0 and repo.passed() == ""
    repo.assert_cleaned_up()

    (repo.fake / "uv-fail").unlink()
    assert repo.ci().returncode == 0
    assert (repo.fake / "uv-call").read_text().strip() == f"{repo.seen()[0]} sync --locked --quiet own-env"


def test_works_from_a_linked_worktree(repo, tmp_path):
    linked = tmp_path / "linked"
    repo.git("worktree", "add", "-q", "-b", "side", str(linked))
    side = repo.commit(cwd=linked)
    result = repo.ci(cwd=linked)
    assert result.returncode == 0, result.stderr
    record = Path(repo.git("rev-parse", "--git-path", "ci-passed", cwd=linked))
    assert record.read_text().strip() == side
    assert repo.passed() == ""
    repo.assert_cleaned_up(worktrees=2)


def test_make_ci_runs_the_script():
    assert "\nci:\n\t./scripts/ci.sh\n" in (ROOT / "Makefile").read_text()
