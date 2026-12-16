from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from rentroute.api.context import ProviderContext
from rentroute.api.models import CacheMode, Commute
from rentroute.api.protocols import CacheEntry


class FakeClock:
    def __init__(self, now: datetime | None = None) -> None:
        self.current = now or datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
        self.monotonic_value = 0.0

    def now(self) -> datetime:
        return self.current

    def monotonic(self) -> float:
        return self.monotonic_value

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)
        self.monotonic_value += seconds


class FakeSleeper:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)


class FakePacer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float]] = []

    def wait(self, endpoint: str, min_interval: float = 0.0) -> None:
        self.calls.append((endpoint, min_interval))


class MemoryCache:
    def __init__(self, clock: FakeClock, mode: CacheMode = CacheMode.NORMAL) -> None:
        self.clock = clock
        self.mode = mode
        self.entries: dict[tuple[str, str], tuple[int, Any, float | None]] = {}

    def get(self, namespace: str, key: str, *, version: int = 1) -> CacheEntry:
        if self.mode is CacheMode.DISABLED:
            return CacheEntry.miss()
        entry = self.entries.get((namespace, key))
        if entry is None:
            return CacheEntry.miss()
        stored_version, value, expires_at = entry
        if stored_version != version:
            return CacheEntry.miss()
        if expires_at is not None and expires_at <= self.clock.now().timestamp():
            return CacheEntry.miss()
        return CacheEntry(True, value)

    def set(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        version: int = 1,
    ) -> None:
        if self.mode is not CacheMode.NORMAL:
            return
        expires = self.clock.now().timestamp() + ttl if ttl is not None else None
        self.entries[(namespace, key)] = (version, value, expires)

    def clear(self) -> None:
        self.entries.clear()


class FakeHttp:
    def __init__(self, responses: list[Any] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retries: int | None = None,
        pacer: Any = None,
        min_interval: float = 0.0,
    ) -> Any:
        self.calls.append(
            {
                "url": url,
                "headers": dict(headers or {}),
                "params": dict(params or {}),
                "pacer": pacer,
                "min_interval": min_interval,
            }
        )
        if pacer is not None:
            pacer.wait(url.split("?")[0], min_interval)
        if not self.responses:
            raise AssertionError(f"unexpected HTTP request: {url}")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def make_context(
    *,
    http: FakeHttp | None = None,
    cache: MemoryCache | None = None,
    clock: FakeClock | None = None,
    mode: CacheMode = CacheMode.NORMAL,
    pacer: FakePacer | None = None,
) -> ProviderContext:
    clock = clock or FakeClock()
    http = http or FakeHttp()
    cache = cache or MemoryCache(clock, mode)
    pacer = pacer or FakePacer()
    return ProviderContext(
        http=http,
        cache=cache,
        clock=clock,
        sleeper=FakeSleeper(clock),
        pacer=pacer,
        user_agent="RentRoute/test (contact: test@example.invalid)",
        cache_mode=mode,
    )


def commute(minutes: int) -> Commute:
    return Commute(duration_seconds=minutes * 60, transfers=0, legs=())


@dataclass
class RecordingProgress:
    events: list[Any] = field(default_factory=list)

    def emit(self, event: Any) -> None:
        self.events.append(event)
