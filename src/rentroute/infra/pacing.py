from __future__ import annotations

import threading
from urllib.parse import urlsplit

from ..api.protocols import Clock, Sleeper
from .clock import SystemClock, ThreadSleeper


def endpoint_key(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


class EndpointPacer:
    """Process-wide minimum interval pacer keyed by endpoint URL path."""

    def __init__(self, clock: Clock, sleeper: Sleeper) -> None:
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}
        self._intervals: dict[str, float] = {}

    def wait(self, endpoint: str, min_interval: float = 0.0) -> None:
        with self._lock:
            interval = max(self._intervals.get(endpoint, 0.0), min_interval)
            if interval > 0:
                self._intervals[endpoint] = interval
            now = self._clock.monotonic()
            last = self._last.get(endpoint)
            if last is not None and interval > 0:
                delay = interval - (now - last)
                if delay > 0:
                    self._sleeper.sleep(delay)
                    now = self._clock.monotonic()
            self._last[endpoint] = now


PROCESS_PACER = EndpointPacer(SystemClock(), ThreadSleeper())
