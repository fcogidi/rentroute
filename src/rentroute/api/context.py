from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from .models import AreaUnit, CacheMode
from .protocols import CacheStore, Clock, HttpTransport, Pacer, Sleeper

PROVIDER_API_VERSION = 1


@dataclass(frozen=True)
class ProviderMetadata:
    name: str
    api_version: int
    description: str
    config: tuple[str, ...] = ()
    optional_config: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    markets: tuple[str, ...] = ()
    provides_coordinates: bool | None = None
    area_unit: AreaUnit | None = None
    attribution: str | None = None
    experimental: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "api_version": self.api_version,
            "description": self.description,
            "config": list(self.config),
            "optional_config": list(self.optional_config),
            "env": dict(self.env),
            "markets": list(self.markets),
            "provides_coordinates": self.provides_coordinates,
            "area_unit": self.area_unit.value if self.area_unit else None,
            "attribution": self.attribution,
            "experimental": self.experimental,
        }


@dataclass(frozen=True)
class ProviderContext:
    http: HttpTransport
    cache: CacheStore
    clock: Clock
    sleeper: Sleeper
    pacer: Pacer
    user_agent: str
    cache_mode: CacheMode = CacheMode.NORMAL
    provider_api_version: int = PROVIDER_API_VERSION
