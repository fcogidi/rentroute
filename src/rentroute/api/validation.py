from __future__ import annotations

import re

from .errors import RouteBudgetError, ValidationError
from .models import SearchQuery

_COUNTRY = re.compile(r"^[A-Za-z]{2}$")
_CURRENCY = re.compile(r"^[A-Za-z]{3}$")


def validate_query(query: SearchQuery) -> None:
    if query.country and not _COUNTRY.fullmatch(query.country.strip()):
        raise ValidationError("country must be an ISO 3166-1 alpha-2 code")

    count = len(query.destinations)
    if count < 1 or count > 3:
        raise ValidationError("provide between one and three destinations")
    for index, destination in enumerate(query.destinations):
        if not destination.query.strip():
            raise ValidationError(f"destination {index + 1} has an empty query")
        if destination.weight <= 0:
            raise ValidationError(f"destination {index + 1} must have a positive weight")

    if query.max_rent is not None:
        if query.rent_currency is None:
            raise ValidationError("a rent ceiling requires a three-letter currency code")
        if query.max_rent < 0:
            raise ValidationError("maximum rent cannot be negative")
        if not _CURRENCY.fullmatch(query.rent_currency):
            raise ValidationError("rent currency must be a three-letter ISO 4217 code")
    if query.min_bedrooms is not None and query.min_bedrooms < 0:
        raise ValidationError("minimum bedrooms cannot be negative")
    if query.min_bathrooms is not None and query.min_bathrooms < 0:
        raise ValidationError("minimum bathrooms cannot be negative")
    if query.min_area is not None:
        if query.min_area_unit is None:
            raise ValidationError("minimum area requires an explicit unit: sqm or sqft")
        if query.min_area < 0:
            raise ValidationError("minimum area cannot be negative")
    if query.max_commute_minutes is not None and query.max_commute_minutes <= 0:
        raise ValidationError("maximum commute must be positive")
    if query.limit <= 0:
        raise ValidationError("limit must be positive")
    if query.max_pages <= 0:
        raise ValidationError("max_pages must be positive")
    if query.route_call_cap <= 0:
        raise ValidationError("route_call_cap must be positive")
    if query.depart or query.date:
        if not query.timezone:
            raise ValidationError(
                "a timezone is required when depart or date is set; "
                "supply an IANA name such as America/Toronto"
            )


def validate_route_budget(query: SearchQuery, selected: int) -> None:
    planned = selected * len(query.destinations)
    if planned > query.route_call_cap:
        raise RouteBudgetError(
            f"route budget exceeded: {selected} listings x {len(query.destinations)} "
            f"destination(s) = {planned} route calls, cap is {query.route_call_cap}. "
            "Reduce the listing limit or destinations, or raise route_call_cap."
        )
