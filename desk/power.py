"""Keep the Mac awake, and wait for its network, while the nightly job runs.

launchd starts the job as soon as the Mac wakes, often before Wi-Fi is back, and macOS is then free to go to
sleep again minutes later. Sleep cuts the connection to Claude in the middle of an answer.
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import time
from typing import Callable

NETWORK_HOST = "api.anthropic.com"  # the one service every ticker needs
NETWORK_WAIT_S = 300
NETWORK_POLL_S = 10

log = logging.getLogger(__name__)


def keep_awake() -> None:
    """Block sleep until this process exits. Does nothing except on macOS.

    -i blocks idle sleep. -s blocks system sleep too, but macOS honors it only on AC power. Neither can be relied
    on once the lid is closed. -w ends caffeinate when this process does, even after a crash.
    """
    if sys.platform != "darwin":
        return
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.warning("Couldn't keep the Mac awake (%s)", type(e).__name__)


def _can_connect() -> bool:
    try:
        with socket.create_connection((NETWORK_HOST, 443), timeout=5):
            return True
    except OSError:
        return False


def wait_for_network(timeout_s: float = NETWORK_WAIT_S, *, can_connect: Callable[[], bool] = _can_connect,
                     sleep: Callable[[float], None] = time.sleep) -> bool:
    """Wait up to about `timeout_s` for the network. False means it never came up; the job runs anyway."""
    waited = 0.0
    while not can_connect():
        if waited >= timeout_s:
            log.warning("No network after %.0f seconds; running anyway", waited)
            return False
        sleep(NETWORK_POLL_S)
        waited += NETWORK_POLL_S
    return True
