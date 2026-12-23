"""Client-side throttling of the HubSpot request rates."""

from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

_API_SPAN_SECONDS = 10.0
_SEARCH_SPAN_SECONDS = 1.0


@dataclass
class _Window:
    """Sliding window of the last calls of one kind."""

    limit: int
    span: float
    calls: deque[float] = field(default_factory=deque)

    def wait(self, now: float) -> float:
        """Return the seconds to wait before one more call fits."""
        while self.calls and self.calls[0] + self.span <= now:
            self.calls.popleft()
        return self.calls[0] + self.span - now if len(self.calls) >= self.limit else 0.0


class RateLimiter:
    """Hold back calls that would exceed a limit. Not shared between threads."""

    def __init__(
        self,
        per_10s: int,
        search_per_second: int = 5,
        *,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        """Set the limits.

        Args:
            per_10s: Calls allowed per 10 seconds outside Search.
            search_per_second: Search calls allowed per second.
            clock: Monotonic time, in seconds.
            sleep: Waits the given number of seconds.
        """
        self._windows = {
            "api": _Window(per_10s, _API_SPAN_SECONDS),
            "search": _Window(search_per_second, _SEARCH_SPAN_SECONDS),
        }
        self._clock = clock
        self._sleep = sleep
        self._blocked_until = 0.0

    def acquire(self, kind: Literal["api", "search"]) -> None:
        """Wait until one more call of this kind is allowed, then count it."""
        window = self._windows[kind]
        while (delay := self._delay(window)) > 0:
            self._sleep(delay)
        window.calls.append(self._clock())

    def observe(self, headers: Mapping[str, str]) -> None:
        """Hold every call back when the response says the server window is used up.

        Args:
            headers: Response headers. Search responses carry no rate-limit header.
        """
        found = {name.lower(): value for name, value in headers.items()}
        remaining = found.get("x-hubspot-ratelimit-remaining")
        interval = found.get("x-hubspot-ratelimit-interval-milliseconds", "")
        if remaining == "0" and interval.isdecimal():
            self._blocked_until = self._clock() + int(interval) / 1000

    def _delay(self, window: _Window) -> float:
        now = self._clock()
        return max(window.wait(now), self._blocked_until - now)
