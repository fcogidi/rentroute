# Development

## Setup and checks

```bash
uv sync --group dev
uv run python -m pytest
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run mypy
uv build
```

The default test suite is offline. It includes model, pipeline, schedule,
cache, HTTP, provider fixture, CLI, MCP, schema, concurrent SQLite, and clean
wheel installation checks. The wheel test builds a small provider distribution,
installs it with RentRoute in a temporary virtual environment, discovers it
through entry points, and completes an in-memory search.

## Fixtures

Sanitized fixtures in `tests/fixtures` record real provider response shapes:
Realtor.ca and Idealista pages, an empty Idealista page, Transitous geocode
results, and a Transitous/MOTIS plan result. Keep credentials, agent contact
details, and raw private configuration out of fixtures.

## Live checks

Normal CI does not run live calls. A manual release check uses user-supplied
free-tier credentials and a small request budget:

1. Run a Canadian `realtorca` search with one or two destinations.
2. Run an international `idealista` search in ES, IT, or PT with one or two
   destinations.
3. Validate the result schema and confirm attribution and pacing.
4. Record the request count in the changelog or release notes.

Transitous requires an application name, version, and contact. Set
`RENTROUTE_CONTACT`; do not scrape bulk data through the plan API.

## Documentation

```bash
uv sync --group docs
uv run mkdocs build --strict
```

The package resources `src/rentroute/schemas/result-v1.json` and
`providers-v1.json` must stay identical to their `docs/schema/` copies. The
schema test enforces both pairs.
