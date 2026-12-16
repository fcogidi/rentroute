# Python API

The documented public surface lives under `rentroute` and `rentroute.api`. Other
modules are internal and may change without a compatibility promise. Importing
RentRoute performs no network calls, file writes, or background work.

## Constructor injection

`Hunter` depends only on the `ListingSource`, `Geocoder`, and `Router` protocols.
A search can run entirely in memory without network access, environment
variables, or provider discovery.

```python
from rentroute import (
    Address, Commute, Destination, GeoPoint, Hunter, Listing, Money,
    RentPeriod, SearchQuery,
)


class ExampleSource:
    metadata = None

    def fetch(self, query: SearchQuery) -> list[Listing]:
        return [
            Listing(
                id="example-1",
                source="example",
                address=Address(display="1 Example St"),
                lat=43.65,
                lon=-79.38,
                rent=Money(1000, "CAD", RentPeriod.MONTH),
            )
        ]


class ExampleGeocoder:
    def geocode(self, text: str) -> GeoPoint:
        return GeoPoint(text, 43.64, -79.38)


class ExampleRouter:
    def plan(self, origin: GeoPoint, destination: GeoPoint, depart=None) -> Commute:
        return Commute(duration_seconds=900, transfers=0)


query = SearchQuery(
    location="Exampleville",
    destinations=(Destination("Work"),),
)
result = Hunter(
    source=ExampleSource(),
    geocoder=ExampleGeocoder(),
    router=ExampleRouter(),
).run(query)
assert result.ranked[0].score_seconds == 900
```

See `examples/custom_providers.py` for the provider metadata version of a custom
source, geocoder, and router.

## Built-in providers

Use `default_context` to construct shared HTTP, SQLite cache, clock, sleeper,
and process pacer services, then construct providers with explicit options.

```python
from rentroute import (
    Destination, Hunter, SearchQuery, default_context,
    get_geocoder, get_router, get_source,
)

context = default_context(env={})
source = get_source("realtorca", context, api_key="rt_your_key")
geocoder = get_geocoder("transitous", context)
router = get_router("transitous", context)

hunter = Hunter(source=source, geocoder=geocoder, router=router, clock=context.clock)
result = hunter.run(SearchQuery(
    location="Toronto",
    destinations=(Destination("Union Station, Toronto"),),
    limit=5,
))
print(result.to_dict())
```

`default_context(env=...)` does not read process environment variables. The CLI
and MCP composition roots explicitly pass their environment mapping.

## Results and models

Public models are immutable dataclasses: money, coordinates, addresses,
listings, legs, commutes, destinations, ranked listings, issues, search results,
and commute-plan results. Use `.to_dict()` for JSON-ready output and
`result.to_dict()` for the shared schema.

- `Money.amount` is a `Decimal` or `None`; `period` is `week`, `month`, `year`,
  or `unknown`. Currency conversion is never performed.
- `Listing.area_sqm` is canonical square metres. Square feet are derived only
  for display.
- `bedrooms` and `rooms_total` are separate. Fractional total rooms are allowed;
  missing bedrooms remain `None`.
- `SearchResult.errors` contains fatal search issues and non-fatal per-listing
  route/geocode issues with `listing_id`. `SearchResult.warnings` contains
  retained rent checks that could not be compared.
- `SearchResult.status` is `ok`, `error`, or `cancelled`.

## Cancellation and progress

Create `CancelToken`, pass it to `Hunter(..., cancel=token)`, and call
`token.cancel()` from another thread. Cancellation is cooperative: the pipeline
checks before each new route call and after blocking operations, preserves
completed listings, and returns status `cancelled`.

Implement `Progress.emit(event)` to observe `ProgressEvent` records. Exceptions
from a progress listener do not change ranking or provider behavior.

## Errors

Catch `RentRouteError` and its public subclasses: `ValidationError`,
`RouteBudgetError`, `ConfigurationError`, `ProviderError`, and the provider
discovery/HTTP errors. Expected errors have short messages. Unexpected
exceptions are not converted into normal no-route results.

## Provider discovery

`get_source`, `get_geocoder`, and `get_router` resolve installed entry points
from `rentroute.sources`, `rentroute.geocoders`, and `rentroute.routers`. The
loader validates provider metadata and the provider API version before
construction. Duplicate provider names fail selection instead of silently
overriding one another.
