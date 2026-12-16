# RentRoute

RentRoute ranks rental listings by scheduled door-to-door public-transit commute time. It requires CPython 3.12 or newer. It ships as a Python library, a local CLI, and an optional local MCP server.
You supply your own third-party API credentials. RentRoute does not run a hosted proxy and does not include analytics.

> [!WARNING]
> This is a personal project, developed primarily for personal use with substantial help from an AI coding agent. It is published as-is as a technical artifact. There is no promise of maintenance, support, or future releases.

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate
pip install rentroute

# RealtyAPI key: https://www.realtyapi.io/
export REALTYAPI_KEY=rt_your_key

rentroute search \
  --location "Downtown Toronto" \
  --destination "Union Station, Toronto" \
  --max-commute 30 \
  --max-rent 2800 --currency CAD \
  --limit 5
```

This asks for listings in Downtown Toronto whose scheduled commute to Union
Station is known and at most 30 minutes, priced at or below CAD 2,800 per month.
`--limit 5` caps how many listings are selected for routing; `--max-commute 30`
removes listings above the commute ceiling, so fewer than five can be returned.
`--max-rent 2800 --currency CAD` drops listings above the monthly rent ceiling;
listings with unknown or incomparable rent are kept with warnings. The quickstart
uses RealtyAPI's Realtor.ca source and Transitous routing. A date or time
requires an IANA timezone:

```bash
rentroute search \
  --location "Toronto" \
  --destination "Union Station, Toronto" \
  --destination "Toronto City Hall" \
  --date 2026-12-20 --depart 09:00 --tz America/Toronto \
  --weight 2 --weight 1 \
  --max-rent 2800 --currency CAD --min-bedrooms 1
```

International rentals in Spain, Italy, and Portugal use the RealtyAPI Idealista
source with the same `REALTYAPI_KEY`:

```bash
rentroute search --source idealista --country ES --location "Madrid" \
  --destination "Puerta del Sol, Madrid" --limit 5
```

Get JSON that validates against the published schema:

```bash
rentroute search --location "Toronto" --destination "Union Station, Toronto" --json -
```

## Python

```python
from rentroute import (
    Destination, Hunter, SearchQuery, default_context,
    get_geocoder, get_router, get_source,
)

context = default_context(env={})
source = get_source("realtorca", context, api_key="rt_your_key")
geocoder = get_geocoder("transitous", context)
router = get_router("transitous", context)

result = Hunter(
    source=source, geocoder=geocoder, router=router, clock=context.clock
).run(SearchQuery(
    location="Toronto",
    destinations=(Destination("Union Station, Toronto"),),
    limit=5,
))
print(result.to_dict())
```

The [Python guide](docs/python.md) also shows constructor injection with custom
providers and no global registration.

## Providers

| Kind | Built-in | Coverage |
| --- | --- | --- |
| Listing source | `realtorca` | Canada through RealtyAPI's Realtor.ca endpoint |
| Listing source | `idealista` | Spain, Italy, Portugal through RealtyAPI's Idealista endpoint |
| Geocoder | `transitous` | Transitous/MOTIS geocoding |
| Router | `transitous` | Scheduled transit and walking routes through Transitous/MOTIS |

External providers use the `rentroute.sources`, `rentroute.geocoders`, and
`rentroute.routers` entry-point groups. See [Provider authoring](docs/providers.md)
and the minimal examples in [`examples/custom_providers.py`](examples/custom_providers.py).

## MCP

Run the optional local MCP server without installing it into a project:

```bash
uvx --from 'rentroute[mcp]' rentroute-mcp
```

The equivalent `pip` install is `pip install 'rentroute[mcp]'`, which installs
`rentroute-mcp`; `python -m rentroute.mcp_server` is also available. Configure
Claude Code, Claude Desktop, Cursor, or Pi with `REALTYAPI_KEY` in the server
environment. The [MCP guide](docs/mcp.md) has copy-paste configurations for each
client and instructions for the one-click Claude Desktop `.mcpb` bundle
attached to [releases](https://github.com/fcogidi/rentroute/releases/latest).
The server exposes `search_rentals`, `plan_commute`, and `list_providers`,
returns concise model-facing text by default, and supports complete JSON text
and structured output.

## Release

The first public release is `0.1.0` (`v0.1.0`). See the
[release notes](docs/release-notes/0.1.0.md). Maintainers should follow the
[release checklist](docs/releasing.md).

## Documentation

- [Quickstart](docs/quickstart.md)
- [CLI reference](docs/cli.md)
- [Python API](docs/python.md)
- [MCP setup](docs/mcp.md)
- [Provider authoring](docs/providers.md)
- [JSON schema and versioning](docs/schema.md)
- [Time, cache, budget, and failures](docs/behavior.md)
- [Market coverage, attribution, and service policies](docs/services.md)
- [Architecture](docs/ARCHITECTURE.md) and [changelog](CHANGELOG.md)

## Development

```bash
uv sync --group dev
uv run python -m pytest
uv run ruff check src tests examples
uv run mypy
```

The default test suite makes no external network calls. Live checks are manual
and use user-provided free-tier credentials.

## License

RentRoute code is Apache-2.0. Data and routing services have separate terms;
see [Service policies](docs/services.md) and [`NOTICE`](NOTICE).
