from datetime import datetime, timedelta, timezone

from desk import lock

NOW = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)


def test_acquire_release(tmp_path):
    p = tmp_path / "x.lock"
    assert lock.acquire(p, NOW)
    assert not lock.acquire(p, NOW + timedelta(minutes=5))
    lock.release(p)
    assert lock.acquire(p, NOW)


def test_stale_lock_is_replaced(tmp_path):
    p = tmp_path / "x.lock"
    assert lock.acquire(p, NOW)
    assert lock.acquire(p, NOW + timedelta(hours=7))


def test_garbage_lock_is_replaced(tmp_path):
    p = tmp_path / "x.lock"
    p.write_text("not a date")
    assert lock.acquire(p, NOW)


def test_naive_timestamp_lock_is_replaced(tmp_path):
    p = tmp_path / "x.lock"
    p.write_text("2026-11-25T00:00")
    assert lock.acquire(p, NOW)
