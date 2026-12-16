# MCP setup

The MCP server is optional. It runs locally over stdio and never needs a remote
RentRoute service.

```bash
pip install 'rentroute[mcp]'
```

The package installs the `rentroute-mcp` command. If you prefer a module entry
point, use `python -m rentroute.mcp_server`.

## Local client configuration

Example for an MCP client that accepts a command, arguments, and environment:

```json
{
  "mcpServers": {
    "rentroute": {
      "command": "rentroute-mcp",
      "args": ["--cache-dir", "/home/you/.cache/rentroute"],
      "env": {
        "REALTYAPI_KEY": "rt_your_key",
        "RENTROUTE_CONTACT": "you@example.com"
      }
    }
  }
}
```

`RENTROUTE_CACHE_DIR` remains available when `--cache-dir` is not passed. For
`plan_commute`, `REALTYAPI_KEY` is not required. For `search_rentals`, provide
the listing source credential through the server environment. Prefer a local
secret mechanism over shell history and avoid putting credentials in process
arguments where local process listings could expose them.

## Trusted server configuration

Provider options and cache paths are server-process configuration. They are not
model-visible tool arguments:

```text
rentroute-mcp [--cache-dir DIR]
              [--source-option KEY=VALUE]...
              [--geocoder-option KEY=VALUE]...
              [--router-option KEY=VALUE]...
```

Repeatable options are applied when the server constructs providers. Use
provider environment variables from `ProviderMetadata.env` for secrets whenever
possible. Provider options and cache paths are server-process configuration;
they are not accepted in MCP tool inputs, so model calls cannot put secrets in
transcripts or redirect credentialed requests to an arbitrary endpoint.

## Tools

### `search_rentals`

Inputs include:

- `location`, optional `country`, and one to three `destinations`. Destination
  objects contain `query`, optional `label`, and positive `weight`.
- Flat rent, bedroom, bathroom, area, property, keyword, and maximum-commute
  filters.
- Optional `departure` with `date`, `time`, and `timezone`. Date or time
  requires an IANA timezone; omitting `departure` routes from now.
- Trusted installed provider names `source`, `geocoder`, and `router`.
- Optional `limit` for filtered candidates selected for routing; when omitted,
  the candidate limit is `route_call_cap // destination_count`.
- `max_pages` (1–5, default 5), `aggregation`, and `route_call_cap` (1–100,
  default 100).
- `response_format` (`concise` default or `detailed`) and one `cache_mode` enum:
  `normal`, `disabled`, or `cache_only`.

It returns the shared search result structure with schema version 1. Expected
validation, configuration, provider, and no-match outcomes are returned as
structured result objects rather than tracebacks.

### `plan_commute`

Arguments include `origin` and `destination` (place strings or coordinate
objects with `lat`, `lon`, and optional `name`), optional `departure`, provider
names, `cache_mode`, and `response_format`. It returns the shared plan result
structure with schema version 1. It constructs only a geocoder and router, so
listing credentials are not required.

### `list_providers`

Lists installed listing sources, geocoders, and routers with descriptions,
markets, configuration requirement names, experimental status, and isolated load
errors. It never returns environment values, provider option values, or
secrets. Its result validates against
[`schema/providers-v1.json`](schema/providers-v1.json).

## Results and errors

Every tool advertises its own strict input schema with descriptions, bounds,
formats, enums, and examples. Extra properties are rejected.

Search and plan tools return:

- `structuredContent`: the complete shared result for every completed domain
  call, including expected domain failures. Argument-schema failures and
  unexpected internal failures do not invent a domain result.
- `outputSchema`: the shared result definitions narrowed to `search_result` or
  `plan_result` for that tool.
- A concise Markdown text block by default, with rank, address, rent, aggregate
  and destination times, listing URL, result counts, and issue counts. It shows
  at most 10 listings and reports omitted listings. Descriptions and provider
  extras are omitted.
- Complete serialized result JSON as text when `response_format="detailed"`.

Fatal domain validation, configuration, source, and route failures set
`isError=true` with a short corrective message and the shared error result in
`structuredContent`. No matches, confirmed no-route outcomes, and partial
per-listing failures are valid domain results with `isError=false`. Malformed
JSON-RPC requests and unknown tools remain protocol errors.

## Progress and cancellation

The server runs the same synchronous pipeline and reports its progress through
MCP progress notifications. Notifications are sent only when the caller supplied
a progress token, use strictly increasing values, report counts rather than
addresses or coordinates, and supply a total during routing once the selected
listing work is known.

Client cancellation connects to the pipeline's cooperative polling points and
stops before another route call, including geocoding and routing in
`plan_commute`. The SDK suppresses the response after client cancellation.
Diagnostics stay on stderr so stdout carries only the MCP transport.

## Cache and provider behavior

The MCP server uses the same pipeline, models, SQLite cache, provider discovery,
and JSON schema as the CLI and Python API. `cache_mode` maps to the existing
cache modes; `disabled` disables cache reads and writes and `cache_only` makes
no network calls, including on misses.

Third-party providers are trusted in-process code with the same privileges as
the MCP server. Install only providers you trust.
