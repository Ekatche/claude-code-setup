"""Client-side throttling, driven by a fake clock."""

import threading
import time as real_time

import pytest

from kit.hubspot.limiter import RateLimiter


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def limiter(time: FakeTime, per_10s: int = 100) -> RateLimiter:
    return RateLimiter(per_10s, clock=time.clock, sleep=time.sleep)


def test_the_101st_api_call_waits_until_the_window_frees() -> None:
    time = FakeTime()
    under_test = limiter(time)
    for _ in range(100):
        under_test.acquire("api")
    assert time.slept == []
    time.now += 4
    under_test.acquire("api")
    assert time.slept == [pytest.approx(6.0)]


def test_the_6th_search_within_one_second_waits() -> None:
    time = FakeTime()
    under_test = limiter(time)
    for _ in range(5):
        under_test.acquire("search")
    assert time.slept == []
    under_test.acquire("search")
    assert time.slept == [pytest.approx(1.0)]


def test_search_calls_do_not_use_the_api_window() -> None:
    time = FakeTime()
    under_test = limiter(time, per_10s=1)
    under_test.acquire("search")
    under_test.acquire("api")
    assert time.slept == []


@pytest.mark.parametrize("name", [str, str.lower])
def test_an_exhausted_server_window_makes_the_next_call_wait(name) -> None:  # type: ignore[no-untyped-def]
    time = FakeTime()
    under_test = limiter(time)
    under_test.observe(
        {
            name("X-HubSpot-RateLimit-Remaining"): "0",
            name("X-HubSpot-RateLimit-Interval-Milliseconds"): "10000",
        }
    )
    under_test.acquire("api")
    assert time.slept == [pytest.approx(10.0)]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {
            "X-HubSpot-RateLimit-Remaining": "3",
            "X-HubSpot-RateLimit-Interval-Milliseconds": "10000",
        },
        {"X-HubSpot-RateLimit-Remaining": "0"},
        {"X-HubSpot-RateLimit-Remaining": "0", "X-HubSpot-RateLimit-Interval-Milliseconds": "soon"},
    ],
)
def test_headers_that_announce_no_exhaustion_are_ignored(headers: dict[str, str]) -> None:
    time = FakeTime()
    under_test = limiter(time)
    under_test.observe(headers)
    under_test.acquire("api")
    assert time.slept == []


class SharedTime:
    """Fake time of several threads. Reading the clock yields, so that they interleave."""

    def __init__(self) -> None:
        self.now = 0.0
        self.last = threading.local()
        self._lock = threading.Lock()

    def clock(self) -> float:
        now = self.now
        self.last.read = now
        real_time.sleep(0)  # gives up the interpreter lock, waits for nothing
        return now

    def sleep(self, seconds: float) -> None:
        wake = self.last.read + seconds
        with self._lock:
            self.now = max(self.now, wake)


def test_threads_sharing_a_limiter_never_exceed_the_window() -> None:
    time = SharedTime()
    under_test = RateLimiter(100, clock=time.clock, sleep=time.sleep)
    start = threading.Barrier(20)
    admitted: list[float] = []

    def call() -> None:
        start.wait()
        for _ in range(3):
            under_test.acquire("search")
            # The last clock reading of a thread is the time its call was counted at.
            admitted.append(time.last.read)

    threads = [threading.Thread(target=call) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(admitted) == 60
    busiest = max(sum(0 <= other - first < 1 - 1e-9 for other in admitted) for first in admitted)
    assert busiest <= 5
