# Changelog

All notable changes to RentRoute are recorded here. The project follows
semantic versioning for public Python and JSON interfaces after release.

## Unreleased

### Added

- One-click Claude Desktop MCPB bundle built with the MCPB 0.4 UV runtime.
- Copy-paste `uvx` configuration examples for Claude Code, Claude Desktop,
  Cursor, and Pi in the MCP guide.
- `.mcpb` bundle artifact in the release workflow.

## 0.1.0 - 2026-12-15

Initial public release.

### Added

- Python API with immutable normalized models, synchronous provider protocols,
  constructor injection, cooperative cancellation, progress events, structured
  issues, and route-call budgets.
- Local `rentroute` CLI with table output, shared versioned JSON output, provider
  discovery, cache management, and actionable validation/configuration errors.
- Optional local MCP server with `search_rentals`, `plan_commute`, and
  `list_providers`, strict input schemas, tool-specific output schemas, concise
  model-facing text, complete detailed JSON text, progress, and cooperative
  cancellation.
- Adaptive CLI presentation with wide and stacked layouts, `--details`, and
  `--no-color`; sanitized remote text, terminal capability detection, progress
  rewriting, and optional Rex-compatible OSC 7501 status reports on interactive
  stderr.
- SQLite cache shared by local processes, with normal, disabled, and cache-only
  modes, provider namespaces, TTLs, payload versions, and corruption recovery.
- Standard-library HTTP transport with timeouts, bounded retries, exponential
  backoff, `Retry-After`, endpoint pacing, and credential redaction.
- `realtorca` source for Canadian rentals through RealtyAPI's Realtor.ca API.
- `idealista` source for Spain, Italy, and Portugal through RealtyAPI's
  Idealista API.
- `transitous` geocoder and scheduled router using the documented MOTIS 2
  endpoints (`/api/v1/geocode`, `/api/v6/plan`) with an offset-aware time
  parameter and process-wide plan pacing.
- Versioned public JSON Schema (`result-v1.json`) and provider authoring docs.
- Offline tests, clean-wheel installation checks, external entry-point provider
  proof, documentation site configuration, and free GitHub CI/Pages workflows.

### Fixed

- Cross-origin HTTP redirects strip credential headers, and HTTPS downgrades
  are rejected.
- Provider configuration and routing validation failures return structured
  result errors through the CLI, Python API, and MCP server.
- Non-finite numbers are rejected at CLI, MCP, model, provider, and HTTP JSON
  boundaries, and JSON serialization is strict.
- Query and departure validation runs before provider construction, so
  malformed queries are not hidden by missing credentials.
- Provider option errors list accepted option names, and CLI corrective hints
  match only recognized validation errors.
- Cache clearing reports failures, JSON stdout is ASCII-safe, closed stdout
  pipes exit cleanly, malformed provider metadata is isolated, and unsafe
  listing URLs are filtered from display.
- MCP progress reports routing totals once selected listing work is known, and
  plan cancellation is covered before route calls.

### Details

- Minimum supported Python: CPython 3.12.
- Supported provider API version: 1.
- Public result schema version: 1; provider discovery schema version: 1.
- Built-in supported sources: `realtorca` (CA), `idealista` (ES, IT, PT).
- CLI exit codes: 0 success including no matches, 1 operational failure, 2
  syntax/query usage error, and 130 interruption.
- MCP provider options and cache paths are server-process arguments, not tool
  inputs. MCP departure fields use `departure.time`, `departure.date`, and
  `departure.timezone`.
