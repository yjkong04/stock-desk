import os

import nightly
from desk import power


def test_keep_awake_holds_sleep_off_until_this_process_exits(monkeypatch):
    seen = []
    monkeypatch.setattr(power.sys, "platform", "darwin")
    monkeypatch.setattr(power.subprocess, "Popen", lambda cmd, **kw: seen.append(cmd))
    power.keep_awake()
    assert seen == [["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())]]


def test_keep_awake_does_nothing_off_macos(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("caffeinate only exists on macOS")

    monkeypatch.setattr(power.sys, "platform", "linux")
    monkeypatch.setattr(power.subprocess, "Popen", boom)
    power.keep_awake()


def test_keep_awake_failure_does_not_stop_the_job(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(power.sys, "platform", "darwin")
    monkeypatch.setattr(power.subprocess, "Popen", missing)
    power.keep_awake()


def test_wait_for_network_returns_once_it_is_up():
    answers, sleeps = [False, False, True], []
    assert power.wait_for_network(can_connect=lambda: answers.pop(0), sleep=sleeps.append)
    assert sleeps == [power.NETWORK_POLL_S] * 2


def test_wait_for_network_gives_up_after_the_timeout():
    sleeps = []
    assert not power.wait_for_network(30, can_connect=lambda: False, sleep=sleeps.append)
    assert sum(sleeps) == 30


def test_main_prepares_the_mac_before_reading_the_clock(monkeypatch, tmp_path):
    steps = []
    monkeypatch.setattr(nightly.config, "LOG_DIR", tmp_path)
    monkeypatch.setattr(nightly.power, "keep_awake", lambda: steps.append("awake"))
    monkeypatch.setattr(nightly.power, "wait_for_network", lambda: steps.append("network"))
    monkeypatch.setattr(nightly, "default_deps", lambda: None)
    monkeypatch.setattr(nightly, "run", lambda **kw: steps.append("run") or "ok")
    assert nightly.main() == 0
    assert steps == ["awake", "network", "run"]
