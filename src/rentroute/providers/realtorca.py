from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, cast

from ..api.context import PROVIDER_API_VERSION, ProviderContext, ProviderMetadata
from ..api.errors import ConfigurationError, ProviderError
from ..api.models import (
    SQM_PER_SQFT,
    Address,
    AreaUnit,
    CacheMode,
    Listing,
    Money,
    RentPeriod,
    SearchQuery,
)
from ..api.protocols import CacheEntry

RESULT_COUNT = 200
DEFAULT_BASE_URL = "https://realtorca.realtyapi.io"
_PAGE_NAMESPACE = "realtorca.pages"
_PAGE_VERSION = 1


class RealtorCaSource:
    metadata = ProviderMetadata(
        name="realtorca",
        api_version=PROVIDER_API_VERSION,
        description="Canadian rental listings through RealtyAPI's Realtor.ca search endpoint.",
        config=("api_key",),
        optional_config=("base_url", "cache_ttl"),
        env={"api_key": "REALTYAPI_KEY"},
        markets=("CA",),
        provides_coordinates=True,
        area_unit=AreaUnit.SQFT,
        attribution="Realtor.ca data via RealtyAPI (https://www.realtyapi.io)",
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
            raise ConfigurationError("realtorca cache_ttl must be a number of seconds") from None
        if not math.isfinite(self.cache_ttl) or self.cache_ttl <= 0:
            raise ConfigurationError("realtorca cache_ttl must be a positive finite number")

    def fetch(self, query: SearchQuery) -> list[Listing]:
        if not query.location.strip():
            raise ConfigurationError("realtorca requires a location")
        if query.country and query.country.upper() != "CA":
            raise ConfigurationError("realtorca supports Canadian locations only (country CA)")
        listings: list[Listing] = []
        for page in range(1, query.max_pages + 1):
            data = self._get_page(query.location, page)
            if data is None:
                break
            page_listings, has_next = data
            listings.extend(page_listings)
            if not has_next or not page_listings:
                break
        return listings

    def _get_page(self, location: str, page: int) -> tuple[list[Listing], bool] | None:
        cache_key = json.dumps(
            {"location": " ".join(location.casefold().split()), "page": page},
            sort_keys=True,
        )
        entry = self.context.cache.get(_PAGE_NAMESPACE, cache_key, version=_PAGE_VERSION)
        if entry.hit:
            decoded = _decode_page(entry)
            if decoded is not None:
                return decoded
        if self.context.cache_mode is CacheMode.CACHE_ONLY:
            return None

        url = f"{self.base_url}/search/bylocation"
        params = {
            "location": location,
            "searchType": "For_Rent",
            "resultCount": str(RESULT_COUNT),
            "page": str(page),
        }
        try:
            data = self.context.http.get_json(
                url,
                headers={"x-realtyapi-key": self.api_key},
                params=params,
            )
        except ProviderError as exc:
            if getattr(exc, "status", None) in (401, 403):
                raise ProviderError(
                    "RealtyAPI rejected the key; check REALTYAPI_KEY or source option api_key"
                ) from exc
            raise ProviderError(f"realtorca request failed: {exc}") from exc

        if not isinstance(data, dict) or not isinstance(data.get("searchResults"), list):
            raise ProviderError("realtorca returned a malformed search response")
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
    source_id = raw.get("id") or raw.get("mlsNumber")
    if not source_id:
        return None
    address_raw = raw.get("address")
    building_raw = raw.get("building")
    property_raw = raw.get("property")
    address = cast(Mapping[str, Any], address_raw) if isinstance(address_raw, Mapping) else {}
    building = cast(Mapping[str, Any], building_raw) if isinstance(building_raw, Mapping) else {}
    property_data = (
        cast(Mapping[str, Any], property_raw) if isinstance(property_raw, Mapping) else {}
    )

    rent_amount = _decimal_or_none(raw.get("priceUnformatted"))
    if rent_amount is None:
        rent_amount = _decimal_or_none(raw.get("price"))
    if rent_amount is None:
        rent_amount = parse_price(property_data.get("shortValue"))
    rent = (
        Money(rent_amount, "CAD", RentPeriod.MONTH) if rent_amount is not None else Money.unknown()
    )

    full_address = str(address.get("full") or "")
    display, city = _split_address(full_address)
    structured = Address(
        display=display,
        country="CA",
        region=address.get("province"),
        city=city,
        postal_code=address.get("postalCode"),
    )
    extras: dict[str, Any] = {}
    if raw.get("mlsNumber"):
        extras["mls_number"] = str(raw["mlsNumber"])

    return Listing(
        id=str(source_id),
        source="realtorca",
        url=str(raw.get("url") or ""),
        address=structured,
        lat=_decimal_float(address.get("latitude")),
        lon=_decimal_float(address.get("longitude")),
        rent=rent,
        bedrooms=_int_or_none(building.get("bedrooms")),
        rooms_total=None,
        bathrooms=_bathrooms(building),
        area_sqm=_area_sqm(building),
        property_type=raw.get("type"),
        building_type=building.get("type"),
        description=str(raw.get("publicRemarks") or "").strip(),
        extras=extras,
    )


def parse_price(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).strip().replace("$", "").replace(",", "")
    if not text:
        return None
    match = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*([KkMm]?)", text)
    if not match:
        return None
    number = Decimal(match.group(1))
    suffix = match.group(2).upper()
    if suffix == "K":
        number *= Decimal(1000)
    elif suffix == "M":
        number *= Decimal(1_000_000)
    return number


def _area_sqm(building: Mapping[str, Any]) -> Decimal | None:
    interior = building.get("sizeInterior")
    if interior:
        match = re.search(r"([0-9]+\.?[0-9]*)\s*m(?:2|²)", str(interior).lower())
        if match:
            value = Decimal(match.group(1))
            return value if value > 0 else None
    for measurement in building.get("floorAreaMeasurements") or []:
        if not isinstance(measurement, Mapping):
            continue
        raw = measurement.get("AreaUnformatted") or measurement.get("Area")
        if not raw:
            continue
        text = str(raw).lower().replace("sqft", "").replace("+", "").replace(",", "").strip()
        range_match = re.search(r"([0-9]+)\s*-\s*([0-9]+)", text)
        if range_match:
            low = Decimal(range_match.group(1))
            return low * SQM_PER_SQFT if low > 0 else None
        digits = re.search(r"([0-9]+(?:\.[0-9]+)?)", text)
        if digits:
            value = Decimal(digits.group(1)) * SQM_PER_SQFT
            return value if value > 0 else None
    return None


def _bathrooms(building: Mapping[str, Any]) -> Decimal | None:
    whole = _decimal_or_none(building.get("bathroomTotal"))
    half = _decimal_or_none(building.get("halfBaths"))
    if whole is None and (half is None or half == 0):
        return None
    return (whole or Decimal(0)) + (half or Decimal(0))


def _split_address(full: str) -> tuple[str, str | None]:
    if not full:
        return "", None
    street, separator, rest = full.partition("|")
    city: str | None = None
    if separator:
        match = re.match(r"\s*([A-Za-z' .-]+?)\s*\(", rest)
        if match:
            city = match.group(1).strip()
        else:
            city = rest.split(",")[0].strip() or None
    street = re.sub(r"\s+", " ", street).strip().title()
    display = f"{street}, {city}" if city else street
    return display, city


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
