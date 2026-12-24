"""Rate limiting and retry-with-backoff for external APIs (EDGAR, yfinance) that don't publish
a safe request rate this codebase can rely on. Used only by `universe_refresh.py` -- the
watchlist-scale fetchers in `desk/fetch/edgar.py`/`company.py` stay untouched since 25 tickers
at a time was never the problem this exists to solve.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import TypeVar

T = TypeVar("T")


class RateLimiter:
    """Blocks in `.wait()` just long enough to keep calls at or below `calls_per_second`,
    measured from the start of the previous call this instance made. The first call never
    waits -- there's nothing before it to space out from."""

    def __init__(self, calls_per_second: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self._min_interval = 1.0 / calls_per_second
        self._clock = clock
        self._sleep = sleep
        self._last_call: float | None = None

    def wait(self) -> None:
        now = self._clock()
        if self._last_call is not None:
            remaining = self._min_interval - (now - self._last_call)
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_call = now


def call_with_backoff(fn: Callable[..., T], *args,
                       max_attempts: int = 3, base_delay: float = 1.0,
                       sleep: Callable[[float], None] = time.sleep,
                       retryable: Sequence[type[BaseException]] = (Exception,),
                       **kwargs) -> T:
    """Call `fn(*args, **kwargs)`, retrying up to `max_attempts` total attempts on any exception
    matching `retryable`, with exponential backoff (`base_delay * 2 ** attempt_index` between
    attempts). Any other exception propagates immediately -- only transient-looking failures
    (timeouts, 5xx/429 HTTP errors, connection errors) belong in `retryable`, never everything.
    Re-raises the last failure if every attempt is exhausted."""
    last_exc: BaseException | None = None
    for attempt in range(max_attempts):
        try:
            return fn(*args, **kwargs)
        except tuple(retryable) as e:
            last_exc = e
            if attempt < max_attempts - 1:
                sleep(base_delay * (2 ** attempt))
    assert last_exc is not None  # max_attempts >= 1 guarantees at least one exception was caught
    raise last_exc
