from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from .models import Commute, GeoPoint, Listing, SearchQuery


class ListingSource(Protocol):
    def fetch(self, query: SearchQuery) -> Sequence[Listing]: ...


class Geocoder(Protocol):
    def geocode(self, text: str) -> GeoPoint | None: ...


class Router(Protocol):
    def plan(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        depart: datetime | None,
    ) -> Commute | None: ...


@dataclass(frozen=True)
class CacheEntry:
    hit: bool
    value: Any = None

    @classmethod
    def miss(cls) -> CacheEntry:
        return cls(False, None)


class CacheStore(Protocol):
    def get(self, namespace: str, key: str, *, version: int = 1) -> CacheEntry: ...

    def set(
        self, namespace: str, key: str, value: Any, *, ttl: float | None = None, version: int = 1
    ) -> None: ...

    def clear(self) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...


class Sleeper(Protocol):
    def sleep(self, seconds: float) -> None: ...


class Pacer(Protocol):
    def wait(self, endpoint: str, min_interval: float = 0.0) -> None: ...


class HttpTransport(Protocol):
    def get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retries: int | None = None,
        pacer: Pacer | None = None,
        min_interval: float = 0.0,
    ) -> Any: ...
