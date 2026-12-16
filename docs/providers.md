# Provider authoring

Providers are trusted in-process Python code. Installing a provider distribution
means trusting its code with the local process's filesystem, network, and
credential access. RentRoute does not sandbox providers.

## Protocols

```python
from collections.abc import Sequence
from datetime import datetime
from rentroute.api import Commute, GeoPoint, Listing, SearchQuery


class ListingSource:
    def fetch(self, query: SearchQuery) -> Sequence[Listing]: ...


class Geocoder:
    def geocode(self, text: str) -> GeoPoint | None: ...


class Router:
    def plan(
        self, origin: GeoPoint, destination: GeoPoint, depart: datetime | None
    ) -> Commute | None: ...
```

Raise `ProviderError` for expected transport, malformed-payload, or upstream
errors. Return `None` for a genuine geocode miss or no-route outcome. Raise
`ConfigurationError` for missing or invalid provider options.

## Metadata and provider API version

Every discoverable provider exposes `metadata` on its class or factory:

```python
from rentroute.api import AreaUnit, ProviderMetadata, PROVIDER_API_VERSION

metadata = ProviderMetadata(
    name="example",
    api_version=PROVIDER_API_VERSION,
    description="Example rental source",
    config=("api_key",),
    optional_config=("base_url", "cache_ttl"),
    env={"api_key": "EXAMPLE_API_KEY"},
    markets=("CA",),
    provides_coordinates=True,
    area_unit=AreaUnit.SQM,
    attribution="Example data",
)
```

Names are stable lowercase strings. `config` lists required configuration names
without values. Unsupported provider API versions fail before the provider is
used. The loader validates the name, version, description, and required method
before a search starts.

## Provider context

A provider factory receives a `ProviderContext` and provider-specific options:

```python
class ExampleSource:
    metadata = metadata

    def __init__(self, context, *, api_key, base_url="https://example.test"):
        self.context = context
        self.api_key = api_key

    def fetch(self, query):
        data = self.context.http.get_json(
            f"{self.base_url}/search",
            headers={"x-api-key": self.api_key},
            params={"location": query.location},
        )
        ...
```

The context contains `http`, `cache`, `clock`, `sleeper`, `pacer`,
`user_agent`, `cache_mode`, and `provider_api_version`. The context never reads
environment variables or holds credentials. The CLI and MCP composition roots
merge metadata environment names into explicit options; embedding callers pass
options directly.

Sources should cache normalized values, not raw upstream responses, and should
respect `cache_mode`. Use the shared endpoint pacer for provider endpoints with
rate limits, including retries.

## Entry points

Publish providers in a separate distribution:

```toml
[project.entry-points."rentroute.sources"]
example = "rentroute_example:ExampleSource"
```

Use `rentroute.geocoders` or `rentroute.routers` for the other kinds. Entry
points resolve to a compatible class or factory receiving
`(context, **options)`. A factory function needs a `metadata` attribute. The
loader calls the entry point only when metadata or the provider is requested.

Built-in and external providers use the same loader. A broken optional provider
is reported during discovery without hiding healthy providers; selecting it
produces an import or compatibility error. Duplicate names are rejected.

## Minimal examples

[`examples/custom_providers.py`](examples/custom_providers.py) contains a
complete minimal source, geocoder, and fixed router. The essential router shape
is:

```python
class FixedRouter:
    metadata = ProviderMetadata(
        name="fixed-router",
        api_version=PROVIDER_API_VERSION,
        description="Returns a fixed scheduled estimate.",
    )

    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context

    def plan(self, origin, destination, depart=None) -> Commute:
        return Commute(duration_seconds=15 * 60, transfers=1, legs=())
```

The source returns coordinates so the pipeline does not need a network. The
router returns a scheduled estimate. Run the examples offline with:

```bash
uv run python -m pytest tests/unit/test_examples.py
```

## Custom routers and self-hosted services

A router can call a self-hosted MOTIS, OpenTripPlanner, or other service through
the shared HTTP transport, as long as it accepts timezone-aware departure values
and returns a `Commute` or `None`.
Normalize route legs to `Leg(mode, name, duration_seconds)` and report
scheduled estimates honestly.

## Caching rules

Use provider namespaces and payload versions through `context.cache`. Cache only
explicit departure plans; never cache “now” plans or no-route outcomes. Include
normalized origin, destination, and departure instant in plan keys. Geocode
successes and misses may be cached without expiry. Never store credentials in
cache keys or payloads.
