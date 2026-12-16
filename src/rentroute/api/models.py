from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

SCHEMA_VERSION = 1
SQM_PER_SQFT = Decimal("0.09290304")


class RentPeriod(StrEnum):
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"
    UNKNOWN = "unknown"


class AreaUnit(StrEnum):
    SQM = "sqm"
    SQFT = "sqft"


class Aggregation(StrEnum):
    WEIGHTED_MEAN = "weighted_mean"
    WORST = "worst"


class CacheMode(StrEnum):
    NORMAL = "normal"
    DISABLED = "disabled"
    CACHE_ONLY = "cache-only"


class SearchStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    CANCELLED = "cancelled"


def _decimal(value: Decimal | int | float | str | None) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _number(value: Decimal | None) -> float | None:
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("number is not finite")
    return number


@dataclass(frozen=True)
class GeoPoint:
    name: str
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.lat) or not math.isfinite(self.lon):
            raise ValueError("coordinates must be finite")

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "lat": self.lat, "lon": self.lon}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> GeoPoint:
        return cls(
            name=str(data.get("name") or ""),
            lat=float(data["lat"]),
            lon=float(data["lon"]),
        )


@dataclass(frozen=True)
class Address:
    display: str = ""
    country: str | None = None
    region: str | None = None
    city: str | None = None
    postal_code: str | None = None
    unit: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "display": self.display,
            "country": self.country,
            "region": self.region,
            "city": self.city,
            "postal_code": self.postal_code,
            "unit": self.unit,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Address:
        return cls(
            display=str(data.get("display") or ""),
            country=data.get("country"),
            region=data.get("region"),
            city=data.get("city"),
            postal_code=data.get("postal_code"),
            unit=data.get("unit"),
        )


@dataclass(frozen=True)
class Money:
    amount: Decimal | None = None
    currency: str | None = None
    period: RentPeriod = RentPeriod.UNKNOWN

    def __post_init__(self) -> None:
        amount = _decimal(self.amount)
        if amount is not None and not amount.is_finite():
            raise ValueError("money amount must be finite")
        object.__setattr__(self, "amount", amount)
        if self.currency is not None:
            object.__setattr__(self, "currency", self.currency.upper())
        object.__setattr__(self, "period", RentPeriod(self.period))

    @classmethod
    def unknown(cls) -> Money:
        return cls()

    @property
    def monthly_amount(self) -> Decimal | None:
        """Convert a known amount and period to a monthly amount."""
        if self.amount is None or self.period is RentPeriod.UNKNOWN:
            return None
        if self.period is RentPeriod.MONTH:
            return self.amount
        if self.period is RentPeriod.WEEK:
            return self.amount * Decimal(52) / Decimal(12)
        if self.period is RentPeriod.YEAR:
            return self.amount / Decimal(12)
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "amount": _number(self.amount),
            "currency": self.currency,
            "period": self.period.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Money:
        return cls(
            amount=_decimal(data.get("amount")),
            currency=data.get("currency"),
            period=RentPeriod(data.get("period") or "unknown"),
        )


@dataclass(frozen=True)
class Destination:
    query: str
    label: str | None = None
    weight: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        weight = _decimal(self.weight)
        if weight is None:
            raise ValueError("destination weight is required")
        if not weight.is_finite():
            raise ValueError("destination weight must be finite")
        object.__setattr__(self, "weight", weight)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "label": self.label,
            "weight": _number(self.weight),
        }


@dataclass(frozen=True)
class ResolvedDestination:
    query: str
    label: str | None
    weight: Decimal
    point: GeoPoint

    @property
    def display_name(self) -> str:
        return self.label or self.query

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "label": self.label,
            "weight": _number(self.weight),
            "name": self.point.name,
            "lat": self.point.lat,
            "lon": self.point.lon,
        }


@dataclass(frozen=True)
class Listing:
    id: str
    source: str
    url: str = ""
    address: Address = field(default_factory=Address)
    lat: float | None = None
    lon: float | None = None
    rent: Money = field(default_factory=Money.unknown)
    bedrooms: int | None = None
    rooms_total: Decimal | None = None
    bathrooms: Decimal | None = None
    area_sqm: Decimal | None = None
    property_type: str | None = None
    building_type: str | None = None
    description: str = ""
    extras: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        rooms_total = _decimal(self.rooms_total)
        bathrooms = _decimal(self.bathrooms)
        area_sqm = _decimal(self.area_sqm)
        for value in (rooms_total, bathrooms, area_sqm):
            if value is not None and not value.is_finite():
                raise ValueError("listing numbers must be finite")
        if self.lat is not None and not math.isfinite(self.lat):
            raise ValueError("listing latitude must be finite")
        if self.lon is not None and not math.isfinite(self.lon):
            raise ValueError("listing longitude must be finite")
        object.__setattr__(self, "rooms_total", rooms_total)
        object.__setattr__(self, "bathrooms", bathrooms)
        object.__setattr__(self, "area_sqm", area_sqm)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "url": self.url,
            "address": self.address.to_dict(),
            "latitude": self.lat,
            "longitude": self.lon,
            "rent": self.rent.to_dict(),
            "bedrooms": self.bedrooms,
            "rooms_total": _number(self.rooms_total),
            "bathrooms": _number(self.bathrooms),
            "area_sqm": _number(self.area_sqm),
            "property_type": self.property_type,
            "building_type": self.building_type,
            "description": self.description,
            "extras": dict(self.extras),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Listing:
        return cls(
            id=str(data["id"]),
            source=str(data["source"]),
            url=str(data.get("url") or ""),
            address=Address.from_dict(data.get("address") or {}),
            lat=_float_or_none(data.get("latitude")),
            lon=_float_or_none(data.get("longitude")),
            rent=Money.from_dict(data.get("rent") or {}),
            bedrooms=_int_or_none(data.get("bedrooms")),
            rooms_total=_decimal(data.get("rooms_total")),
            bathrooms=_decimal(data.get("bathrooms")),
            area_sqm=_decimal(data.get("area_sqm")),
            property_type=data.get("property_type"),
            building_type=data.get("building_type"),
            description=str(data.get("description") or ""),
            extras=dict(data.get("extras") or {}),
        )


@dataclass(frozen=True)
class Leg:
    mode: str
    name: str = ""
    duration_seconds: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "name": self.name,
            "duration_seconds": self.duration_seconds,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Leg:
        return cls(
            mode=str(data["mode"]),
            name=str(data.get("name") or ""),
            duration_seconds=int(data.get("duration_seconds") or 0),
        )


@dataclass(frozen=True)
class Commute:
    duration_seconds: int
    transfers: int = 0
    legs: tuple[Leg, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "legs", tuple(self.legs))

    @property
    def minutes(self) -> float:
        return round(self.duration_seconds / 60.0, 1)

    def summary(self) -> str:
        parts: list[str] = []
        for leg in self.legs:
            if leg.mode == "WALK":
                parts.append("walk")
            elif leg.name:
                parts.append(leg.name)
        return " + ".join(dict.fromkeys(parts)) or "direct"

    def to_dict(self) -> dict[str, Any]:
        return {
            "duration_seconds": self.duration_seconds,
            "duration_minutes": self.minutes,
            "transfers": self.transfers,
            "legs": [leg.to_dict() for leg in self.legs],
            "summary": self.summary(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Commute:
        return cls(
            duration_seconds=int(data["duration_seconds"]),
            transfers=int(data.get("transfers") or 0),
            legs=tuple(Leg.from_dict(item) for item in (data.get("legs") or [])),
        )


@dataclass(frozen=True)
class DestinationCommute:
    destination_index: int
    commute: Commute | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "destination_index": self.destination_index,
            "commute": self.commute.to_dict() if self.commute else None,
        }


@dataclass(frozen=True)
class RankedListing:
    listing: Listing
    commutes: tuple[DestinationCommute, ...]
    score_seconds: Decimal | None = None

    @property
    def score_minutes(self) -> float | None:
        if self.score_seconds is None:
            return None
        return round(float(self.score_seconds) / 60.0, 1)

    def to_dict(self, rank: int) -> dict[str, Any]:
        return {
            "rank": rank,
            "listing": self.listing.to_dict(),
            "commutes": [item.to_dict() for item in self.commutes],
            "score_seconds": _number(self.score_seconds),
            "score_minutes": self.score_minutes,
        }


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    listing_id: str | None = None
    destination_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "listing_id": self.listing_id,
            "destination_index": self.destination_index,
        }


@dataclass(frozen=True)
class SearchQuery:
    location: str = ""
    country: str | None = None
    destinations: tuple[Destination, ...] = ()
    depart: str | None = None
    date: str | None = None
    timezone: str | None = None
    max_rent: Decimal | None = None
    rent_currency: str | None = None
    min_bedrooms: int | None = None
    min_bathrooms: Decimal | None = None
    min_area: Decimal | None = None
    min_area_unit: AreaUnit | None = None
    property_type: str | None = None
    keywords: tuple[str, ...] = ()
    max_commute_minutes: Decimal | None = None
    limit: int = 25
    max_pages: int = 2
    aggregation: Aggregation = Aggregation.WEIGHTED_MEAN
    route_call_cap: int = 50

    def __post_init__(self) -> None:
        object.__setattr__(self, "destinations", tuple(self.destinations))
        object.__setattr__(self, "keywords", tuple(self.keywords))
        numeric_fields = {
            "max_rent": _decimal(self.max_rent),
            "min_bathrooms": _decimal(self.min_bathrooms),
            "min_area": _decimal(self.min_area),
            "max_commute_minutes": _decimal(self.max_commute_minutes),
        }
        for name, value in numeric_fields.items():
            if value is not None and not value.is_finite():
                raise ValueError(f"{name} must be a finite number")
            object.__setattr__(self, name, value)
        if self.min_area_unit is not None:
            object.__setattr__(self, "min_area_unit", AreaUnit(self.min_area_unit))
        if self.rent_currency is not None:
            object.__setattr__(self, "rent_currency", self.rent_currency.upper())
        object.__setattr__(self, "aggregation", Aggregation(self.aggregation))

    def destination_count(self) -> int:
        return len(self.destinations)

    def to_dict(self) -> dict[str, Any]:
        return {
            "location": self.location,
            "country": self.country,
            "destinations": [destination.to_dict() for destination in self.destinations],
            "depart": self.depart,
            "date": self.date,
            "timezone": self.timezone,
            "max_rent": _number(self.max_rent),
            "rent_currency": self.rent_currency,
            "min_bedrooms": self.min_bedrooms,
            "min_bathrooms": _number(self.min_bathrooms),
            "min_area": _number(self.min_area),
            "min_area_unit": self.min_area_unit.value if self.min_area_unit else None,
            "property_type": self.property_type,
            "keywords": list(self.keywords),
            "max_commute_minutes": _number(self.max_commute_minutes),
            "limit": self.limit,
            "max_pages": self.max_pages,
            "aggregation": self.aggregation.value,
            "route_call_cap": self.route_call_cap,
        }


@dataclass(frozen=True)
class SearchResult:
    query: SearchQuery
    status: SearchStatus = SearchStatus.OK
    destinations: tuple[ResolvedDestination, ...] = ()
    ranked: tuple[RankedListing, ...] = ()
    counts: Mapping[str, int] = field(default_factory=dict)
    errors: tuple[Issue, ...] = ()
    warnings: tuple[Issue, ...] = ()
    attributions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "kind": "search",
            "status": self.status.value,
            "query": self.query.to_dict(),
            "destinations": [destination.to_dict() for destination in self.destinations],
            "counts": dict(self.counts),
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": [issue.to_dict() for issue in self.warnings],
            "attributions": list(self.attributions),
            "ranked": [item.to_dict(rank) for rank, item in enumerate(self.ranked, start=1)],
        }


@dataclass(frozen=True)
class PlanResult:
    status: SearchStatus = SearchStatus.OK
    origin: GeoPoint | None = None
    destination: GeoPoint | None = None
    departure: datetime | None = None
    commute: Commute | None = None
    errors: tuple[Issue, ...] = ()
    attributions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "kind": "plan",
            "status": self.status.value,
            "origin": self.origin.to_dict() if self.origin else None,
            "destination": self.destination.to_dict() if self.destination else None,
            "departure": self.departure.isoformat() if self.departure else None,
            "commute": self.commute.to_dict() if self.commute else None,
            "errors": [issue.to_dict() for issue in self.errors],
            "attributions": list(self.attributions),
        }


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)
