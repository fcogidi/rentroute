from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from ..api.context import PROVIDER_API_VERSION, ProviderContext, ProviderMetadata
from ..api.errors import ConfigurationError, ProviderError
from ..api.models import (
    Address,
    AreaUnit,
    CacheMode,
    Listing,
    Money,
    RentPeriod,
    SearchQuery,
)
from ..api.protocols import CacheEntry

RESULT_COUNT = 50
DEFAULT_BASE_URL = "https://idealista.realtyapi.io"
_PAGE_NAMESPACE = "idealista.pages"
_PAGE_VERSION = 1
_COUNTRIES = {"ES", "IT", "PT"}


class IdealistaSource:
    metadata = ProviderMetadata(
        name="idealista",
        api_version=PROVIDER_API_VERSION,
        description=(
            "Rental listings in Spain, Italy, and Portugal through RealtyAPI's Idealista endpoints."
        ),
        config=("api_key",),
        optional_config=("base_url", "cache_ttl"),
        env={"api_key": "REALTYAPI_KEY"},
        markets=("ES", "IT", "PT"),
        provides_coordinates=True,
        area_unit=AreaUnit.SQM,
        attribution="Idealista data via RealtyAPI (https://www.realtyapi.io)",
    )

    def __init__(
        self,
        context: ProviderContext,
        *,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        cache_ttl: str | float = 3600,
    ) -> None:
        if not str(api_key).strip():
            raise ConfigurationError(
                "RealtyAPI key missing; set REALTYAPI_KEY or pass source option api_key"
            )
        self.context = context
        self.api_key = str(api_key).strip()
        self.base_url = str(base_url).rstrip("/")
        try:
            self.cache_ttl = float(cache_ttl)
        except (TypeError, ValueError):
            raise ConfigurationError("idealista cache_ttl must be a number of seconds") from None
        if not math.isfinite(self.cache_ttl) or self.cache_ttl <= 0:
            raise ConfigurationError("idealista cache_ttl must be a positive finite number")

    def fetch(self, query: SearchQuery) -> list[Listing]:
        if not query.location.strip():
            raise ConfigurationError("idealista requires a location")
        country = (query.country or "").upper()
        if country not in _COUNTRIES:
            raise ConfigurationError(
                "idealista requires country ES, IT, or PT via the query country field"
            )
        listings: list[Listing] = []
        for page in range(1, query.max_pages + 1):
            data = self._get_page(query.location, country, page)
            if data is None:
                break
            page_listings, has_next = data
            listings.extend(page_listings)
            if not has_next or not page_listings:
                break
        return listings

    def _get_page(
        self, location: str, country: str, page: int
    ) -> tuple[list[Listing], bool] | None:
        cache_key = json.dumps(
            {
                "location": " ".join(location.casefold().split()),
                "country": country,
                "page": page,
            },
            sort_keys=True,
        )
        entry = self.context.cache.get(_PAGE_NAMESPACE, cache_key, version=_PAGE_VERSION)
        if entry.hit:
            decoded = _decode_page(entry)
            if decoded is not None:
                return decoded
        if self.context.cache_mode is CacheMode.CACHE_ONLY:
            return None

        params = {
            "location": location,
            "country": country.lower(),
            "searchType": "For_Rent",
            "resultCount": str(RESULT_COUNT),
            "page": str(page),
            "locale": "en",
        }
        try:
            data = self.context.http.get_json(
                f"{self.base_url}/search/bylocation",
                headers={"x-realtyapi-key": self.api_key},
                params=params,
            )
        except ProviderError as exc:
            if getattr(exc, "status", None) in (401, 403):
                raise ProviderError(
                    "RealtyAPI rejected the key; check REALTYAPI_KEY or source option api_key"
                ) from exc
            raise ProviderError(f"idealista request failed: {exc}") from exc

        if not isinstance(data, dict) or not isinstance(data.get("searchResults"), list):
            raise ProviderError("idealista returned a malformed search response")
        listings = [
            listing
            for raw in data["searchResults"]
            if isinstance(raw, Mapping)
            for listing in [_map_listing(raw)]
            if listing is not None
        ]
        has_next = bool(data.get("nextPage"))
        self.context.cache.set(
            _PAGE_NAMESPACE,
            cache_key,
            {"listings": [item.to_dict() for item in listings], "has_next": has_next},
            ttl=self.cache_ttl,
            version=_PAGE_VERSION,
        )
        return listings, has_next


def _decode_page(entry: CacheEntry) -> tuple[list[Listing], bool] | None:
    value = entry.value
    if not isinstance(value, Mapping) or not isinstance(value.get("listings"), list):
        return None
    try:
        listings = [Listing.from_dict(item) for item in value["listings"]]
        return listings, bool(value.get("has_next"))
    except (KeyError, TypeError, ValueError):
        return None


def _map_listing(raw: Mapping[str, Any]) -> Listing | None:
    source_id = raw.get("propertyCode") or raw.get("id")
    if not source_id:
        return None
    country = str(raw.get("country") or "").upper() or None
    address = Address(
        display=str(raw.get("address") or ""),
        country=country,
        region=raw.get("province"),
        city=raw.get("municipality"),
        postal_code=raw.get("postalCode") or raw.get("zipCode"),
        unit=None,
    )
    amount = _decimal_or_none(raw.get("price"))
    currency, period = _parse_currency_period(raw.get("currency"))
    rent = Money(amount, currency, period) if amount is not None else Money.unknown()
    extras: dict[str, Any] = {}
    for key in ("operation", "status"):
        if raw.get(key) is not None:
            extras[key] = raw[key]
    return Listing(
        id=str(source_id),
        source="idealista",
        url=str(raw.get("url") or ""),
        address=address,
        lat=_decimal_float(raw.get("latitude")),
        lon=_decimal_float(raw.get("longitude")),
        rent=rent,
        bedrooms=_int_or_none(raw.get("rooms")),
        rooms_total=_decimal_or_none(raw.get("totalRooms")),
        bathrooms=_decimal_or_none(raw.get("bathrooms")),
        area_sqm=_area_sqm(raw.get("size")),
        property_type=raw.get("propertyType"),
        building_type=raw.get("extendedPropertyType") or raw.get("propertyType"),
        description=str(raw.get("description") or "").strip(),
        extras=extras,
    )


def _parse_currency_period(value: Any) -> tuple[str | None, RentPeriod]:
    if value is None:
        return None, RentPeriod.UNKNOWN
    text = str(value).strip()
    if not text:
        return None, RentPeriod.UNKNOWN
    currency_part, separator, period_part = text.partition("/")
    currency_text = currency_part.strip()
    mapping = {"€": "EUR", "EUR": "EUR", "eur": "EUR"}
    currency = mapping.get(currency_text)
    if currency is None and re.fullmatch(r"[A-Za-z]{3}", currency_text):
        currency = currency_text.upper()
    if not separator:
        return currency, RentPeriod.UNKNOWN
    period_text = period_part.strip().casefold()
    periods = {
        "week": RentPeriod.WEEK,
        "weekly": RentPeriod.WEEK,
        "month": RentPeriod.MONTH,
        "monthly": RentPeriod.MONTH,
        "year": RentPeriod.YEAR,
        "yearly": RentPeriod.YEAR,
    }
    return currency, periods.get(period_text, RentPeriod.UNKNOWN)


def _area_sqm(value: Any) -> Decimal | None:
    amount = _decimal_or_none(value)
    if amount is None or amount <= 0:
        return None
    return amount


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except Exception:
        return None
    return parsed if parsed.is_finite() else None


def _decimal_float(value: Any) -> float | None:
    parsed = _decimal_or_none(value)
    if parsed is None:
        return None
    number = float(parsed)
    return number if math.isfinite(number) else None


def _int_or_none(value: Any) -> int | None:
    parsed = _decimal_or_none(value)
    if parsed is None or parsed != parsed.to_integral_value():
        return None
    return int(parsed)
