# Contributing to RentRoute

## Development setup

```bash
uv sync --group dev
uv run python -m pytest
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run mypy
```

The suite is offline. Do not add live HTTP calls to normal tests. Put provider
responses and upstream error cases in sanitized fixtures under `tests/fixtures`.

## Change expectations

- Keep the engine independent of provider names and source-specific parsing.
- Keep the base package and CLI free of third-party runtime dependencies.
- Add or update a test for changed public behavior.
- Avoid redundant tests and validations that duplicate an earlier boundary.
- Update `CHANGELOG.md` for user-visible changes.
- Keep credentials, raw private configuration, and unsanitized responses out of
  commits, fixtures, logs, and error messages.

## Providers

Built-in and external providers use the same entry-point loader. A new provider
must expose `ProviderMetadata`, declare its provider API version, validate its
own options, and implement the relevant protocol. See `docs/providers.md` and
`examples/custom_providers.py`.

Install only providers you trust. RentRoute loads them in the local Python
process with the same filesystem, network, and environment access as the host.

## Live checks

Live verification uses user-provided free-tier credentials and a small request
budget. Record the source, departure specification, request count, and output
schema version in the pull request. Do not commit keys.

Release maintainers should follow the [release checklist](docs/releasing.md).
