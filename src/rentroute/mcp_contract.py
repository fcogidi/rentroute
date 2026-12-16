from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import date as date_type
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from typing import Annotated, Any, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from .api.discovery import ProviderInfo
from .api.errors import redact_text
from .api.models import Aggregation, AreaUnit, Destination, SearchQuery
from .api.progress import ProgressEvent
from .terminal import safe_url, sanitize_text

_PLACE_QUERY = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_COUNTRY = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$")]
_CURRENCY = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{3}$")]
_TIME = Annotated[str, StringConstraints(pattern=r"^(?:[01]?[0-9]|2[0-3]):[0-5][0-9]$")]
_NAME = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_MARKDOWN_SPECIAL = re.compile(r"([\\`*])")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class DestinationInput(_StrictModel):
    query: _PLACE_QUERY = Field(
        description="Place query to geocode, such as an address or station name.",
        examples=["Union Station, Toronto"],
    )
    label: str | None = Field(
        default=None,
        description="Optional short label shown for this destination.",
        examples=["Work"],
    )
    weight: float = Field(
        default=1,
        gt=0,
        description="Positive weight in the weighted-mean commute score.",
    )


class DepartureInput(_StrictModel):
    date: date_type | None = Field(
        default=None,
        description="Future departure date; requires timezone.",
        examples=["2026-12-20"],
    )
    time: _TIME | None = Field(
        default=None,
        description="Local departure time in HH:MM format; requires timezone.",
        examples=["09:00"],
    )
    timezone: _NAME | None = Field(
        default=None,
        description="IANA timezone name required when date or time is set.",
        examples=["America/Toronto"],
    )

    @model_validator(mode="after")
    def _require_timezone(self) -> DepartureInput:
        if (self.date is not None or self.time is not None) and self.timezone is None:
            raise ValueError("date or time requires timezone")
        return self


class CoordinateInput(_StrictModel):
    name: str | None = Field(default=None, description="Optional display name for the point.")
    lat: float = Field(ge=-90, le=90, description="Latitude in decimal degrees.")
    lon: float = Field(ge=-180, le=180, description="Longitude in decimal degrees.")


class SearchInput(_StrictModel):
    model_config = ConfigDict(extra="forbid", title="search_rentals")

    location: _PLACE_QUERY = Field(
        description="Neighborhood, city, or address for the listing source.",
        examples=["Toronto"],
    )
    country: _COUNTRY | None = Field(
        default=None,
        description="ISO 3166-1 alpha-2 country code; required by idealista.",
        examples=["CA"],
    )
    destinations: list[DestinationInput] = Field(
        min_length=1,
        max_length=3,
        description="One to three destinations to rank listings against.",
    )
    departure: DepartureInput | None = Field(
        default=None,
        description="Optional scheduled departure; omit to route from now.",
    )
    max_rent: float | None = Field(
        default=None,
        ge=0,
        description=(
            "Monthly rent ceiling; requires currency; listings with unknown, unknown-period, "
            "or different-currency rent are retained with warnings."
        ),
    )
    currency: _CURRENCY | None = Field(
        default=None,
        description="ISO 4217 three-letter rent currency code, such as CAD or EUR.",
    )
    min_bedrooms: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Minimum bedrooms; lower bound only; larger counts and unknown counts are retained."
        ),
    )
    min_bathrooms: float | None = Field(
        default=None,
        ge=0,
        description="Minimum bathrooms; listings with unknown bathroom counts are retained.",
    )
    min_area: float | None = Field(
        default=None,
        ge=0,
        description=(
            "Minimum total interior listing area in min_area_unit; requires min_area_unit; "
            "not individual room dimensions; unknown areas are retained."
        ),
    )
    min_area_unit: Literal["sqm", "sqft"] | None = Field(
        default=None,
        description="Unit for min_area: square metres or square feet.",
    )
    property_type: str | None = Field(
        default=None,
        description=(
            "Case-insensitive property or building label filter; unknown labels are retained "
            "and this does not mean the unit is unshared."
        ),
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="Keywords that must appear in listing text.",
    )
    max_commute_minutes: float | None = Field(
        default=None,
        gt=0,
        description="Exclude listings with a missing or over-limit commute to any destination.",
    )
    source: _NAME = Field(
        default="realtorca",
        description="Installed listing source name; call list_providers to discover options.",
    )
    geocoder: _NAME = Field(
        default="transitous",
        description="Installed geocoder name.",
    )
    router: _NAME = Field(
        default="transitous",
        description="Installed router name.",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Maximum filtered candidates selected for routing; omit to use the full "
            "route-call budget divided by destination count."
        ),
    )
    max_pages: int = Field(
        default=5,
        ge=1,
        le=5,
        description="Maximum listing pages fetched from the source.",
    )
    aggregation: Literal["weighted_mean", "worst"] = Field(
        default="weighted_mean",
        description="Aggregate commute mode used to rank listings.",
    )
    route_call_cap: int = Field(
        default=100,
        ge=1,
        le=100,
        description=(
            "Maximum route calls before cache hits; controls how many filtered candidates "
            "can be routed and planned work must stay at or below it."
        ),
    )
    cache_mode: Literal["normal", "disabled", "cache_only"] = Field(
        default="normal",
        description="Cache behavior: normal, disabled, or cache_only (no network calls on misses).",
    )
    response_format: Literal["concise", "detailed"] = Field(
        default="concise",
        description=(
            "concise returns a compact model-facing ranking; detailed returns complete result "
            "JSON as text."
        ),
    )

    @model_validator(mode="after")
    def _require_filter_companions(self) -> SearchInput:
        if self.max_rent is not None and self.currency is None:
            raise ValueError("max_rent requires currency")
        if self.min_area is not None and self.min_area_unit is None:
            raise ValueError("min_area requires min_area_unit")
        return self


class PlanInput(_StrictModel):
    model_config = ConfigDict(extra="forbid", title="plan_commute")

    origin: _PLACE_QUERY | CoordinateInput = Field(description="Origin place query or coordinates.")
    destination: _PLACE_QUERY | CoordinateInput = Field(
        description="Destination place query or coordinates."
    )
    departure: DepartureInput | None = Field(
        default=None,
        description="Optional scheduled departure; omit to route from now.",
    )
    geocoder: _NAME = Field(default="transitous", description="Installed geocoder name.")
    router: _NAME = Field(default="transitous", description="Installed router name.")
    cache_mode: Literal["normal", "disabled", "cache_only"] = Field(
        default="normal",
        description="Cache behavior: normal, disabled, or cache_only (no network calls on misses).",
    )
    response_format: Literal["concise", "detailed"] = Field(
        default="concise",
        description=(
            "concise returns a compact model-facing summary; detailed returns complete result "
            "JSON as text."
        ),
    )


class ListProvidersInput(_StrictModel):
    model_config = ConfigDict(extra="forbid", title="list_providers")

    kind: Literal["sources", "geocoders", "routers"] | None = Field(
        default=None,
        description="Optional provider kind filter.",
    )


def search_query(data: SearchInput) -> SearchQuery:
    departure = data.departure
    return SearchQuery(
        location=data.location,
        country=data.country,
        destinations=tuple(
            Destination(
                query=item.query,
                label=item.label,
                weight=Decimal(str(item.weight)),
            )
            for item in data.destinations
        ),
        depart=departure.time if departure else None,
        date=departure.date.isoformat() if departure and departure.date else None,
        timezone=departure.timezone if departure else None,
        max_rent=_decimal(data.max_rent),
        rent_currency=data.currency,
        min_bedrooms=data.min_bedrooms,
        min_bathrooms=_decimal(data.min_bathrooms),
        min_area=_decimal(data.min_area),
        min_area_unit=AreaUnit(data.min_area_unit) if data.min_area_unit else None,
        property_type=data.property_type,
        keywords=tuple(data.keywords),
        max_commute_minutes=_decimal(data.max_commute_minutes),
        limit=(
            data.limit
            if data.limit is not None
            else max(1, data.route_call_cap // len(data.destinations))
        ),
        max_pages=data.max_pages,
        aggregation=Aggregation(data.aggregation),
        route_call_cap=data.route_call_cap,
    )


def departure_fields(data: DepartureInput | None) -> tuple[str | None, str | None, str | None]:
    if data is None:
        return None, None, None
    return (
        data.time,
        data.date.isoformat() if data.date else None,
        data.timezone,
    )


def validation_message(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(sanitize_text(item) for item in error.get("loc", ()))
        message = sanitize_text(error.get("msg", "invalid value"))
        parts.append(f"{location}: {message}" if location else message)
    return "Invalid arguments: " + "; ".join(parts)


def input_schema(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()


def result_output_schema(kind: Literal["search_result", "plan_result"]) -> dict[str, Any]:
    base = _load_schema("result-v1.json")
    return {
        "$schema": base["$schema"],
        "$id": base["$id"],
        "title": f"RentRoute {kind.replace('_', ' ')} v1",
        "type": "object",
        "$ref": f"#/$defs/{kind}",
        "$defs": base["$defs"],
    }


def providers_output_schema() -> dict[str, Any]:
    return _load_schema("providers-v1.json")


def build_tools() -> list[Any]:
    from mcp import types

    return [
        types.Tool(
            name="search_rentals",
            title="Search rentals",
            description=(
                "Search one listing source and rank rentals by scheduled public-transit commute "
                "to one to three destinations. Filters are lower bounds where described as "
                "minimums. Listings with unknown bedroom, bathroom, area, rent, or property "
                "metadata are retained, so check listing fields and warnings before treating a "
                "listing as verified. Area means total listing area, not room dimensions. Exact "
                "bedroom count, shared occupancy or roommates, room dimensions, and move-in "
                "availability cannot be filtered. Only candidates that fit the route_call_cap "
                "and optional limit are routed, and max_pages bounds fetched source pages, so "
                "results are not an exhaustive market listing. Returns "
                "structured result-v1 data and concise markdown by default. Each selected listing "
                "is routed to every destination. Use list_providers when source or country "
                "support is uncertain."
            ),
            input_schema=input_schema(SearchInput),
            output_schema=result_output_schema("search_result"),
            annotations=types.ToolAnnotations(
                read_only_hint=False,
                destructive_hint=False,
                idempotent_hint=True,
                open_world_hint=True,
            ),
        ),
        types.Tool(
            name="plan_commute",
            title="Plan commute",
            description=(
                "Plan one scheduled public-transit commute between an origin and destination. "
                "No listing API credentials are required. Returns structured result-v1 data "
                "and concise markdown by default."
            ),
            input_schema=input_schema(PlanInput),
            output_schema=result_output_schema("plan_result"),
            annotations=types.ToolAnnotations(
                read_only_hint=False,
                destructive_hint=False,
                idempotent_hint=True,
                open_world_hint=True,
            ),
        ),
        types.Tool(
            name="list_providers",
            title="List providers",
            description=(
                "List installed listing sources, geocoders, and routers with markets, "
                "configuration requirement names, experimental status, and isolated load errors. "
                "Never returns environment values or provider option values."
            ),
            input_schema=input_schema(ListProvidersInput),
            output_schema=providers_output_schema(),
            annotations=types.ToolAnnotations(
                read_only_hint=True,
                open_world_hint=False,
            ),
        ),
    ]


def providers_payload(infos: Sequence[ProviderInfo]) -> dict[str, Any]:
    providers = []
    for info in infos:
        item = info.to_dict()
        if item.get("error"):
            item["error"] = redact_text(sanitize_text(item["error"]))
        providers.append(item)
    return {
        "schema_version": 1,
        "kind": "providers",
        "providers": providers,
    }


def concise_search_text(payload: Mapping[str, Any]) -> str:
    if payload.get("status") == "error":
        return error_text(payload)
    ranked = list(payload.get("ranked") or [])
    counts = payload.get("counts") or {}
    errors = list(payload.get("errors") or [])
    warnings = list(payload.get("warnings") or [])
    route_budget = counts.get("route_call_budget") or (payload.get("query") or {}).get(
        "route_call_cap", 0
    )
    after_filters = counts.get("after_filters", 0)
    selected = counts.get("selected", 0)
    lines = [
        "Search results: "
        f"{len(ranked)} ranked, {counts.get('fetched', 0)} fetched, "
        f"{after_filters} after filters, {selected} selected, "
        f"{counts.get('route_calls', 0)}/{route_budget} route calls, "
        f"{len(errors)} errors, {len(warnings)} warnings."
    ]
    if after_filters > selected:
        lines.append(
            f"Only {selected} of {after_filters} filtered listings were routed; "
            f"{after_filters - selected} were omitted by the route-call budget."
        )
    if payload.get("status") == "cancelled":
        lines.append("Search cancelled; completed listings are shown below.")
    if not ranked:
        lines.append("No listings matched.")
    for index, item in enumerate(ranked[:10], start=1):
        listing = item.get("listing") or {}
        address = listing.get("address") or {}
        address_text = sanitize_text(address.get("display") or listing.get("id") or "")
        score = item.get("score_minutes")
        score_text = f"{score:.1f} min" if isinstance(score, (int, float)) else "?"
        lines.append(
            f"{index}. {_md(score_text)} · {_md(address_text)} · {_money_text(listing.get('rent'))}"
        )
        destination_parts = []
        for destination_commute in item.get("commutes") or []:
            destination_index = int(destination_commute.get("destination_index", 0)) + 1
            commute = destination_commute.get("commute")
            if commute is None:
                state = _payload_route_state(payload, listing.get("id"), destination_index - 1)
                value = state
            else:
                value = f"{_commute_minutes(commute)} min"
            destination_parts.append(f"To {destination_index}: {value}")
        if destination_parts:
            lines.append("   " + " · ".join(destination_parts))
        url = safe_url(str(listing.get("url") or ""))
        if url:
            lines.append(f"   {url}")
    if len(ranked) > 10:
        lines.append(
            f"{len(ranked) - 10} more listings omitted from text. "
            "Use response_format=detailed for complete JSON."
        )
    return "\n".join(lines)


def concise_plan_text(payload: Mapping[str, Any]) -> str:
    if payload.get("status") == "error":
        return error_text(payload)
    errors = list(payload.get("errors") or [])
    commute = payload.get("commute")
    lines: list[str] = []
    if payload.get("status") == "cancelled":
        lines.append("Commute plan cancelled.")
    if commute is None:
        lines.append("No route found." if errors else "No commute returned.")
    else:
        lines.append(
            f"Commute: {_commute_minutes(commute)} min · transfers {commute.get('transfers', 0)}"
        )
        summary = sanitize_text(commute.get("summary") or "")
        if summary:
            lines.append(f"Summary: {_md(summary)}")
        legs = list(commute.get("legs") or [])
        if legs:
            lines.append("Legs:")
            for leg in legs:
                name = sanitize_text(leg.get("name") or "")
                mode = sanitize_text(leg.get("mode") or "")
                duration = leg.get("duration_seconds", 0) / 60
                suffix = f": {_md(name)}" if name else ""
                lines.append(f"- {_md(mode)}{suffix} ({duration:.0f} min)")
    origin = payload.get("origin") or {}
    destination = payload.get("destination") or {}
    if origin:
        lines.append(f"From: {_md(sanitize_text(origin.get('name') or 'origin'))}")
    if destination:
        lines.append(f"To: {_md(sanitize_text(destination.get('name') or 'destination'))}")
    if payload.get("departure"):
        lines.append(f"Departure: {sanitize_text(payload['departure'])}")
    if errors:
        lines.append(f"Errors: {len(errors)}")
    return "\n".join(lines)


def detailed_text(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False)


def error_text(payload: Mapping[str, Any]) -> str:
    errors = list(payload.get("errors") or [])
    if not errors:
        return "Error: the request failed."
    messages = []
    for issue in errors[:3]:
        message = sanitize_text(issue.get("message") or issue.get("code") or "request failed")
        messages.append(f"Error: {_md(message)}")
    if len(errors) > 3:
        messages.append(f"... and {len(errors) - 3} more errors.")
    return "\n".join(messages)


def providers_text(payload: Mapping[str, Any]) -> str:
    providers = list(payload.get("providers") or [])
    if not providers:
        return "No providers installed."
    lines = ["Installed providers:"]
    for item in providers:
        kind = sanitize_text(item.get("kind") or "")
        name = sanitize_text(item.get("name") or "")
        error = item.get("error")
        if error:
            lines.append(f"- {kind}/{name}: error: {_md(sanitize_text(error))}")
            continue
        metadata = item.get("metadata") or {}
        description = _md(sanitize_text(metadata.get("description") or ""))
        details = []
        markets = metadata.get("markets") or []
        if markets:
            details.append("markets " + ", ".join(sanitize_text(m) for m in markets))
        config = metadata.get("config") or []
        if config:
            details.append("config " + ", ".join(sanitize_text(c) for c in config))
        env = metadata.get("env") or {}
        if env:
            details.append("env " + ", ".join(sanitize_text(value) for value in env.values()))
        if metadata.get("experimental"):
            details.append("experimental")
        suffix = f" ({'; '.join(details)})" if details else ""
        lines.append(f"- {kind}/{name}: {description}{suffix}")
    return "\n".join(lines)


def progress_message(event: ProgressEvent) -> str | None:
    data = event.data
    kind = event.kind
    if kind == "search_started":
        return "search started"
    if kind == "fetch_started":
        return "fetching listings"
    if kind == "fetch_completed":
        return f"fetched {data.get('count', 0)} listings"
    if kind == "filter_completed":
        return f"filtered to {data.get('count', 0)} listings"
    if kind == "destination_resolved":
        return f"resolved destination {int(data.get('destination_index', 0)) + 1}"
    if kind == "routing_started":
        return (
            f"routing {data.get('selected', 0)} listings to "
            f"{data.get('destinations', 0)} destinations"
        )
    if kind == "listing_routed":
        return f"routed listing {data.get('index', 0)} of {data.get('total', 0)}"
    if kind == "routing_completed":
        return f"routed {data.get('routed', 0)} listings"
    if kind == "search_completed":
        return f"search {data.get('status', 'completed')}"
    return None


def _payload_route_state(
    payload: Mapping[str, Any], listing_id: object, destination_index: int
) -> str:
    for issue in payload.get("errors") or []:
        if (
            issue.get("listing_id") == listing_id
            and issue.get("destination_index") == destination_index
        ):
            if issue.get("code") == "route_failed":
                return "error"
            if issue.get("code") == "no_route":
                return "none"
    return "?"


def _commute_minutes(commute: Mapping[str, Any]) -> str:
    if "duration_minutes" in commute and commute["duration_minutes"] is not None:
        return f"{float(commute['duration_minutes']):.0f}"
    return f"{float(commute.get('duration_seconds', 0)) / 60:.0f}"


def _money_text(value: Any) -> str:
    if not isinstance(value, Mapping):
        return "?"
    amount = value.get("amount")
    if amount is None:
        return "?"
    try:
        amount_value = Decimal(str(amount))
    except InvalidOperation:
        return "?"
    currency = sanitize_text(value.get("currency") or "?")
    period = str(value.get("period") or "unknown")
    suffix = {"week": "/wk", "month": "/mo", "year": "/yr"}.get(period, "/?")
    return f"{currency} {_format_amount(amount_value)}{suffix}"


def _md(value: str) -> str:
    escaped = _MARKDOWN_SPECIAL.sub(r"\\\1", sanitize_text(value))
    return escaped.replace("|", "\\|")


def _format_amount(amount: Decimal) -> str:
    if amount == amount.to_integral_value():
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


def _decimal(value: float | int | Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _load_schema(name: str) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        json.loads(files("rentroute.schemas").joinpath(name).read_text(encoding="utf-8")),
    )
