"""A throwaway copy of the app, with made-up data and no way to reach the real thing."""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from scripts.dashboard_check import world

INSIDE_APP = Path(__file__).parent / "inside_app"
MARKER = "dashboard-check.json"      # marks a folder as ours, so stop() never deletes anything else
SECRET_NAMES = ("FINNHUB_API_KEY", "FRED_API_KEY", "SEC_USER_AGENT", "ANTHROPIC_API_KEY", "XAI_API_KEY")


class SandboxError(RuntimeError):
    pass


@dataclass(frozen=True)
class Sandbox:
    home: Path
    port: int = 0
    pid: int = 0

    @property
    def app(self) -> Path:
        return self.home / "app"

    @property
    def data(self) -> Path:
        return self.home / "data"

    @property
    def evidence(self) -> Path:
        """Screenshots and scripts from using the copy by hand. stop() keeps this folder."""
        return self.home / "evidence"

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def env(self) -> dict[str, str]:
        """The app's settings. Keys are blank: the app's .env loader never overrides a variable that is set."""
        env = {**os.environ, **{name: "" for name in SECRET_NAMES}}
        env.update(DESK_DATA_DIR=str(self.data), DESK_FIDELITY_DIR=str(self.home / "fidelity"),
                   DESK_CLAUDE_BIN="/nonexistent/claude", SEC_USER_AGENT="dashboard check (offline)",
                   PYTHONPATH=str(self.app), PYTHONDONTWRITEBYTECODE="1",
                   DASHBOARD_CHECK_APP=str(self.app), DASHBOARD_CHECK_WORLD=str(self.home / "world.json"))
        return env


def source_files(source: Path) -> list[Path]:
    """Files git knows about or would add. That leaves out .env and data/, which .gitignore covers."""
    listed = subprocess.run(["git", "-C", str(source), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True, check=True).stdout.decode()
    names = [Path(n) for n in listed.split("\0") if n]
    return [n for n in names if (source / n).is_file() and n.name != ".env" and n.parts[0] != "data"]


def describe_version(source: Path) -> str:
    """Which code is being checked, so a verdict can be matched to the commit that gets pushed."""
    source = source.resolve()
    if (source.parent / MARKER).is_file():
        return "a throwaway copy, not a commit"

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(source), *args], capture_output=True, text=True, check=True).stdout.strip()

    try:
        commit = git("rev-parse", "--verify", "HEAD")
        changed = git("status", "--porcelain")
    except subprocess.CalledProcessError:
        return "code with no commit"
    return f"{commit} plus uncommitted changes" if changed else commit


def copy_app(source: Path) -> Sandbox:
    """Copy the code at `source` into a new temporary folder, with no Git history and no data."""
    source = source.resolve()
    if not (source / "app.py").is_file():
        raise SandboxError(f"There is no app.py in {source}.")
    home = Path(tempfile.mkdtemp(prefix="dashboard-check-")).resolve()
    box = Sandbox(home)
    if (source.parent / MARKER).is_file():  # already a throwaway copy: it isn't a Git folder
        shutil.copytree(source, box.app, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        for name in source_files(source):
            target = box.app / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
    _save(box)
    return box


def seed(box: Sandbox) -> None:
    (box.home / "world.json").write_text(json.dumps(world.as_json()))
    (box.home / "FACTS.md").write_text(world.facts_markdown())
    done = subprocess.run([sys.executable, str(INSIDE_APP / "seed.py"), str(box.home / "world.json")],
                          cwd=box.app, env=box.env(), capture_output=True, text=True)
    if done.returncode:
        raise SandboxError("The made-up data could not be loaded into this version of the app:\n" + done.stderr[-3000:])


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _save(box: Sandbox) -> None:
    (box.home / MARKER).write_text(json.dumps({"port": box.port, "pid": box.pid}))


def load(home: Path) -> Sandbox:
    marker = home / MARKER
    if not marker.is_file():
        raise SandboxError(f"{home} was not made by the dashboard check.")
    return Sandbox(home.resolve(), **json.loads(marker.read_text()))


def start(source: Path) -> Sandbox:
    """Copy, load the made-up data, and open the app on a free port of this machine only."""
    copied = copy_app(source)
    seed(copied)
    # app.py's folder must also hold the script Streamlit runs, or the app's own fonts aren't served.
    entry = copied.app / "_offline_app.py"
    shutil.copy2(INSIDE_APP / "offline_app.py", entry)
    port = _free_port()
    with (copied.home / "server.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", str(entry),
             "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true",
             "--browser.gatherUsageStats", "false", "--server.fileWatcherType", "none"],
            cwd=copied.app, env=copied.env(), stdout=log, stderr=log, start_new_session=True)
    box = Sandbox(copied.home, port, server.pid)
    _save(box)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if server.poll() is not None:
            break
        try:
            # No proxy: this is a request to our own machine.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(box.url + "/_stcore/health", timeout=2):
                return box
        except OSError:
            time.sleep(0.3)
    raise SandboxError(f"The dashboard didn't start. See {box.home / 'server.log'}.")


def stop(home: Path, keep_files: bool = False) -> None:
    """Stop the app and delete the copy. Anything saved in its evidence folder stays."""
    box = load(home)
    if box.pid:
        try:
            os.killpg(box.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if keep_files:
        return
    if not box.evidence.is_dir() or not any(box.evidence.iterdir()):
        shutil.rmtree(box.home)
        return
    for item in box.home.iterdir():
        if item == box.evidence:
            continue
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
