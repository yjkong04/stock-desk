"""A lock file so two nightly runs never overlap. Locks older than 6h are treated as stale."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from desk import clock, config


def acquire(path: Path, now: datetime, stale_hours: float = config.STALE_LOCK_HOURS) -> bool:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            started = clock.parse(path.read_text().strip())
        except ValueError:
            started = None
        if started is not None and started.tzinfo is None:
            started = None
        if started is not None and now - started < timedelta(hours=stale_hours):
            return False
        path.unlink(missing_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        f.write(clock.iso(now))
    return True


def release(path: Path) -> None:
    Path(path).unlink(missing_ok=True)
