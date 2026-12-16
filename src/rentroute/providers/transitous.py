from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from ..api.context import PROVIDER_API_VERSION, ProviderContext, ProviderMetadata
from ..api.errors import ConfigurationError, ProviderError, ValidationError
from ..api.models import CacheMode, Commute, GeoPoint, Leg
from ..api.protocols import CacheEntry

DEFAULT_BASE_URL = "https://api.transitous.org/api"
DEFAULT_MIN_INTERVAL = 3.5
DEFAULT_CACHE_TTL = 21600.0
_ROUTE_NAMESPACE = "transitous.plan"
_ROUTE_VERSION = 1
_GEOCODE_NAMESPACE = "transitous.geocode"
_GEOCODE_VERSION = 1


class TransitousGeocoder:
    metadata = ProviderMetadata(
        name="transitous",
        api_version=PROVIDER_API_VERSION,
        description="Geocoding through Transitous/MOTIS.",
        optional_config=("base_url",),
        attribution=(
            "Transitous (https://transitous.org/sources/); "
            "OpenStreetMap contributors (https://www.openstreetmap.org/copyright)"
        ),
    )

    def __init__(self, context: ProviderContext, *, base_url: str = DEFAULT_BASE_URL) -> None:
        self.context = context
        self.base_url = str(base_url).rstrip("/")

    def geocode(self, text: str) -> GeoPoint | None:
        key = " ".join(text.casefold().split())
        entry = self.context.cache.get(_GEOCODE_NAMESPACE, key, version=_GEOCODE_VERSION)
        if entry.hit:
            point = _decode_point(entry)
            if point is not None or entry.value is None:
                return point
        if self.context.cache_mode is CacheMode.CACHE_ONLY:
            return None

        try:
            data = self.context.http.get_json(
                f"{self.base_url}/v1/geocode",
                params={"text": text},
            )
        except ProviderError as exc:
            if getattr(exc, "status", None) == 404 or "not found" in str(exc).casefold():
                result = None
            else:
                raise ProviderError(f"Transitous geocode failed: {exc}") from exc
        else:
            if not isinstance(data, list):
                raise ProviderError("Transitous geocode returned a malformed response")
            result = None
            for item in data:
                if not isinstance(item, Mapping):
                    continue
                try:
                    lat = float(item["lat"])
                    lon = float(item["lon"])
                    if not math.isfinite(lat) or not math.isfinite(lon):
                        continue
                    result = GeoPoint(
                        name=str(item.get("name") or item.get("display_name") or text),
                        lat=lat,
                        lon=lon,
                    )
                    break
                except (KeyError, TypeError, ValueError):
                    continue

        self.context.cache.set(
            _GEOCODE_NAMESPACE,
            key,
            result.to_dict() if result else None,
            version=_GEOCODE_VERSION,
        )
        return result


class TransitousRouter:
    metadata = ProviderMetadata(
        name="transitous",
        api_version=PROVIDER_API_VERSION,
        description="Scheduled transit and walking routes through Transitous/MOTIS.",
        optional_config=("base_url", "min_interval", "cache_ttl"),
        attribution=(
            "Transitous (https://transitous.org/sources/); "
            "OpenStreetMap contributors (https://www.openstreetmap.org/copyright)"
        ),
    )

    def __init__(
        self,
        context: ProviderContext,
        *,
        base_url: str = DEFAULT_BASE_URL,
        min_interval: str | float = DEFAULT_MIN_INTERVAL,
        cache_ttl: str | float = DEFAULT_CACHE_TTL,
    ) -> None:
        self.context = context
        self.base_url = str(base_url).rstrip("/")
        try:
            self.min_interval = float(min_interval)
            self.cache_ttl = float(cache_ttl)
        except (TypeError, ValueError):
            raise ConfigurationError(
                "transitous min_interval and cache_ttl must be numbers"
            ) from None
        if not math.isfinite(self.min_interval) or self.min_interval < 0:
            raise ConfigurationError("transitous min_interval must be a non-negative finite number")
        if not math.isfinite(self.cache_ttl) or self.cache_ttl <= 0:
            raise ConfigurationError("transitous cache_ttl must be a positive finite number")

    def plan(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        depart: datetime | None = None,
    ) -> Commute | None:
        cache_key: str | None = None
        if depart is not None:
            if depart.tzinfo is None or depart.tzinfo.utcoffset(depart) is None:
                raise ValidationError("depart must be timezone-aware")
            now = self.context.clock.now().astimezone(UTC)
            if depart.astimezone(UTC) < now:
                raise ValidationError(
                    f"departure {depart.isoformat()} is in the past; "
                    "choose a future time or omit it to route from now"
                )
            origin_key = f"{origin.lat:.6f},{origin.lon:.6f}"
            destination_key = f"{destination.lat:.6f},{destination.lon:.6f}"
            instant = depart.astimezone(UTC).isoformat()
            cache_key = f"{origin_key}|{destination_key}|{instant}"
            entry = self.context.cache.get(_ROUTE_NAMESPACE, cache_key, version=_ROUTE_VERSION)
            if entry.hit:
                commute = _decode_commute(entry.value)
                if commute is not None:
                    return commute

        if self.context.cache_mode is CacheMode.CACHE_ONLY:
            return None

        params = {
            "fromPlace": f"{origin.lat:.6f},{origin.lon:.6f}",
            "toPlace": f"{destination.lat:.6f},{destination.lon:.6f}",
            "realtimeMode": "OFF",
        }
        if depart is not None:
            params["time"] = depart.isoformat()
        try:
            data = self.context.http.get_json(
                f"{self.base_url}/v6/plan",
                params=params,
                pacer=self.context.pacer,
                min_interval=self.min_interval,
            )
        except ProviderError as exc:
            raise ProviderError(f"Transitous plan failed: {exc}") from exc

        if not isinstance(data, Mapping):
            raise ProviderError("Transitous plan returned a malformed response")
        itineraries = _list_field(data, "itineraries")
        direct = _list_field(data, "direct")
        candidates = [item for item in (*itineraries, *direct) if isinstance(item, Mapping)]
        if not candidates:
            return None
        fastest = min(candidates, key=_duration)
        commute = _parse_itinerary(fastest)
        if cache_key is not None:
            self.context.cache.set(
                _ROUTE_NAMESPACE,
                cache_key,
                commute.to_dict(),
                ttl=self.cache_ttl,
                version=_ROUTE_VERSION,
            )
        return commute


def _decode_point(entry: CacheEntry) -> GeoPoint | None:
    if isinstance(entry.value, Mapping):
        try:
            return GeoPoint.from_dict(entry.value)
        except (KeyError, TypeError, ValueError):
            return None
    return None


def _decode_commute(value: Any) -> Commute | None:
    if not isinstance(value, Mapping):
        return None
    try:
        return Commute.from_dict(value)
    except (KeyError, TypeError, ValueError):
        return None


def _list_field(data: Mapping[str, Any], name: str) -> list[Any]:
    value = data.get(name)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ProviderError(f"Transitous plan field {name!r} is not a list")
    return value


def _duration(item: Mapping[str, Any]) -> int:
    value = item.get("duration")
    if value is None or isinstance(value, bool):
        raise ProviderError("Transitous itinerary has an invalid duration")
    try:
        return int(str(value))
    except (TypeError, ValueError):
        raise ProviderError("Transitous itinerary has an invalid duration") from None


def _parse_itinerary(item: Mapping[str, Any]) -> Commute:
    duration = _duration(item)
    if duration < 0:
        raise ProviderError("Transitous itinerary has a negative duration")
    transfers = _int_or_zero(item.get("transfers"))
    legs_data = item.get("legs") or []
    if not isinstance(legs_data, list):
        raise ProviderError("Transitous itinerary legs are not a list")
    legs: list[Leg] = []
    for raw in legs_data:
        if not isinstance(raw, Mapping):
            continue
        mode = str(raw.get("mode") or "OTHER").upper()
        short = str(raw.get("routeShortName") or "").strip()
        long_name = str(raw.get("routeLongName") or "").strip()
        display = str(raw.get("displayName") or "").strip()
        if short and long_name and not long_name.startswith(short):
            name = f"{short} {long_name}"
        else:
            name = long_name or short or display
        legs.append(
            Leg(
                mode=mode,
                name=name,
                duration_seconds=max(0, _int_or_zero(raw.get("duration"))),
            )
        )
    return Commute(duration_seconds=duration, transfers=transfers, legs=tuple(legs))


def _int_or_zero(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
