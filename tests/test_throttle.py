from desk.fetch import throttle


class FakeClock:
    def __init__(self, start=0.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def test_rate_limiter_does_not_sleep_on_first_call():
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=FakeClock(), sleep=sleeps.append)
    limiter.wait()
    assert sleeps == []


def test_rate_limiter_sleeps_remaining_interval_on_fast_second_call():
    clock = FakeClock()
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=clock, sleep=sleeps.append)  # min interval 0.5s
    limiter.wait()
    clock.advance(0.1)  # only 0.1s elapsed, need 0.5s between calls
    limiter.wait()
    assert sleeps == [0.4]


def test_rate_limiter_does_not_sleep_if_enough_time_already_passed():
    clock = FakeClock()
    sleeps = []
    limiter = throttle.RateLimiter(2.0, clock=clock, sleep=sleeps.append)
    limiter.wait()
    clock.advance(1.0)  # well over the 0.5s minimum interval
    limiter.wait()
    assert sleeps == []


def test_call_with_backoff_returns_first_success():
    assert throttle.call_with_backoff(lambda: 42, sleep=lambda s: None) == 42


def test_call_with_backoff_retries_then_succeeds():
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 2:
            raise ConnectionError("boom")
        return "ok"

    sleeps = []
    result = throttle.call_with_backoff(flaky, max_attempts=3, base_delay=1.0, sleep=sleeps.append,
                                        retryable=(ConnectionError,))
    assert result == "ok"
    assert len(attempts) == 2
    assert sleeps == [1.0]  # base_delay * 2**0 before the second attempt


def test_call_with_backoff_raises_after_exhausting_attempts():
    def always_fails():
        raise ConnectionError("boom")

    import pytest
    with pytest.raises(ConnectionError):
        throttle.call_with_backoff(always_fails, max_attempts=3, base_delay=0.01,
                                   sleep=lambda s: None, retryable=(ConnectionError,))


def test_call_with_backoff_does_not_catch_non_retryable_exceptions():
    def type_error():
        raise TypeError("not retryable")

    import pytest
    with pytest.raises(TypeError):
        throttle.call_with_backoff(type_error, sleep=lambda s: None, retryable=(ConnectionError,))
