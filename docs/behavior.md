# Time, cache, budget, and failures

## Search order

A search validates the query and departure before spending API calls. It then
fetches listings, applies local filters, checks the route budget, resolves
destinations, routes each selected listing to every destination, computes
aggregate scores, applies maximum-commute constraints, and ranks results.
Known scores sort shortest first; incomplete commutes sort last. Equal scores
retain source order. Source order is deterministic for identical normalized
inputs.

## Time and timezone

A query with `depart` or `date` requires an explicit IANA timezone. RentRoute
does not infer a zone from the source, machine, or destination.

- `HH:MM` and `H:MM` local times are accepted.
- `YYYY-MM-DD` is accepted; a date without a time defaults to 09:00 local time.
- Without a date, a time that has already passed today rolls to tomorrow.
- An explicitly past date/time is an error.
- Ambiguous daylight-saving times use `fold=0` (the first occurrence).
- Nonexistent local times, such as a spring-forward gap, are rejected.
- Missing IANA timezone data is an actionable error. Install the `tzdata`
  package where the operating system does not provide zone data. RentRoute does
  not substitute a fixed offset.

Router calls require timezone-aware, non-past datetimes. Transitous uses an
offset-aware `time` parameter. All durations are scheduled estimates; they do
not include live delays, traffic, or guaranteed arrival times.

## Route-call budget

The default route-call cap is 50 per search in the CLI and Python API and 100
through the MCP tool. Budget usage is selected listing count multiplied by
destination count, computed before cache hits. An over-budget query fails before
routing and explains how to reduce the listing limit or destinations, or raise
the cap. Cache hits do not hide an over-budget query.

## Cache modes and contents

The default cache is a SQLite database shared by local processes. Use
`--cache-dir`, `--no-cache`, or `--cache-only` to control it. `--no-cache` and
`--cache-only` cannot be combined. Cache-only mode makes no network calls,
including on misses.

- Listing pages are cached as normalized listings with the configured TTL.
- Geocode successes and misses are cached without expiry.
- Explicit-departure plans are cached with a provider TTL. Plan keys include
  normalized origin, destination, and the departure instant in UTC, so
  equivalent departure timezones share an entry.
- “Now” plans and no-route outcomes are not cached.
- Missing, corrupt, expired, version-mismatched, or malformed entries become
  misses. Writes are atomic SQLite transactions.
- Credentials never appear in cache keys or cached payloads.

`rentroute cache clear` removes cached rows. The MCP and CLI use the same cache
implementation.

## Failure behavior

Query failures, unresolved required destinations, source-wide failures, and
route-budget failures return structured errors before routing starts. A
geocoding or routing error for one listing does not abort other listings; the
listing remains unscored and the issue identifies the listing and destination.

Unknown rent, bedrooms, bathrooms, area, or property labels do not silently
exclude a listing from a filter. Rent checks that cannot be compared are
reported as warnings with the listing ID. When a maximum commute is set, a
listing must have every destination commute known and within the limit.

Cancellation is cooperative. The pipeline checks a thread-safe signal before
each new route call and after blocking operations, stops before another route
call, preserves completed results, and returns status `cancelled`. It does not
abort an active socket.

Progress events cover fetch, filter, destination resolution, routing start,
routing completion, completed listings, and search completion. A failing
progress listener does not change ranking or provider behavior.

On an interactive terminal, the CLI turns these events into one transient
stderr status line and optional Rex-compatible OSC 7501 activity reports
(`working`, `done`, `error`, `idle`) for terminals that consume them. Progress
is suppressed for redirected stderr, `--quiet`, and `TERM=dumb`; status reports
are also suppressed for JSON output and redirected streams. The MCP server maps
the same events to opt-in progress notifications with monotonic values, counts,
no addresses or coordinates, and routing totals once the selected listing work
is known. Cooperative cancellation connects to the same polling points in both
search and `plan_commute`.

## Error types

Expected failures use the public `RentRouteError` hierarchy: validation, route
budget, configuration, provider, provider discovery, provider compatibility,
provider import, and HTTP errors. Messages identify the offending option,
accepted values, and next action where applicable. Missing credentials name the
required environment variable and never print its value. Unexpected exceptions
are not reported as normal no-route outcomes. CLI usage and query validation
failures exit 2, operational failures exit 1, successful empty searches exit 0,
and interruption exits 130.
