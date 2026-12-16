# JSON schema and versioning

RentRoute publishes two machine-readable schemas:

- [`result-v1.json`](schema/result-v1.json) covers shared search and plan
  results. It is also packaged at `rentroute/schemas/result-v1.json`. Python
  `.to_dict()`, CLI JSON output, and MCP `structuredContent` use this schema.
- [`providers-v1.json`](schema/providers-v1.json) covers the MCP
  `list_providers` discovery result. It is also packaged at
  `rentroute/schemas/providers-v1.json`.

MCP tools advertise their own `outputSchema` built from the shared result
definitions, narrowed to `search_result` for `search_rentals` and `plan_result`
for `plan_commute`. This lets clients validate structured output against the
variant that tool returns without accepting the other result kind.

## Top-level shape

Every result has:

- `schema_version`: `1`
- `kind`: `search` or `plan`
- `status`: `ok`, `error`, or `cancelled`

A `search` result also contains the original `query`, resolved `destinations`,
`counts`, `errors`, `warnings`, `attributions`, and the ordered `ranked`
listings. Each ranked listing has its rank, normalized listing fields, an
ordered per-destination `commutes` array (each entry may be `null` if that
destination failed), and aggregate `score_seconds` / `score_minutes`.

A `plan` result contains optional resolved `origin` and `destination`, optional
`departure`, optional `commute`, `errors`, and `attributions`. It uses the same
commute, geo point, and issue definitions.

Normalized listing fields include original rent amount, ISO currency code, rent
period, canonical `area_sqm`, separate bedrooms and total rooms, bathrooms,
coordinates, structured address fields, URL, source name, source ID, and
allow-listed extras. Unknown values are `null`, never zero.

## Versioning policy

Optional additive fields may appear without a schema version change. Removing a
field, renaming a field, or changing its meaning requires a new schema version.
Public Python and JSON interfaces follow semantic versioning after release;
breaking changes require a major version and migration notes. Provider
compatibility is versioned separately through the RentRoute provider API
version.

The schema allows additional properties so additive fields remain forward
compatible. Validation tests check schema parity between both package resources
and their documentation copies.
