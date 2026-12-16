# Market coverage, attribution, and service policies

RentRoute code is licensed under Apache-2.0. The code license permits
commercial use. Third-party data and routing services have separate terms, and
the Apache-2.0 license does not grant access to those services or change their
terms.

## Supported listing sources

| Source | Markets | Notes |
| --- | --- | --- |
| `realtorca` | Canada | RealtyAPI's Realtor.ca `/search/bylocation` endpoint |
| `idealista` | Spain, Italy, Portugal | RealtyAPI's Idealista `/search/bylocation` endpoint; RealtyAPI describes this endpoint as unofficial |

Both sources use `REALTYAPI_KEY` and a free RealtyAPI tier. Cache listing pages
to reduce usage and check RealtyAPI's current pricing and terms. RealtyAPI
endpoints return public listing data; RentRoute does not scrape portal HTML,
emulate private apps, bypass access controls, or rotate proxies.

Source coverage varies by market and inventory. RealtyAPI/Realtor.ca coordinates
and area may be missing for some listings; missing values remain unknown.
Square footage ranges use the source's lower bound when no explicit interior
area is available. Room-counting conventions vary by market; bedrooms and total
rooms remain separate and are not inferred from one another.

## Routing and geocoding

The built-in geocoder and router use Transitous, a community-run MOTIS service.
RentRoute uses the MOTIS 2 geocode endpoint (`/api/v1/geocode`) and plan endpoint
(`/api/v6/plan`); plans send an offset-aware `time` parameter and request
scheduled results with `realtimeMode=OFF`.

- Every request sends an application name, version, and contact in the
  `User-Agent`. Set `RENTROUTE_CONTACT` to a real contact address or URL.
- Plan requests wait at least 3.5 seconds apart by default within one local
  process; retries use the same endpoint pacer.
- Credit Transitous at <https://transitous.org/sources/> and OpenStreetMap
  contributors at <https://www.openstreetmap.org/copyright>.
- The hosted Transitous API is intended for open-source, non-commercial,
  light-resource projects. Commercial users must choose another router or
  operate an appropriate routing service.
- Coordinate with Transitous before high-volume or automated use. Do not scrape
  bulk data through the plan API; Transitous publishes its source data
  separately.
- Consider supporting Transitous at <https://transitous.org/donate/>.

Attribution strings are included in CLI output, MCP results, and JSON
`attributions`. They are not legal advice; check each service's current terms.

## Privacy and credentials

Selected providers receive the addresses, destinations, and coordinates you
search, just as they would in their own applications. RentRoute adds no
telemetry, analytics, or tracking. Credentials come from explicit local options
or the environment. They are not committed, logged, included in result JSON, or
sent to a service other than the intended provider.

The MCP and CLI run locally. No RentRoute service receives queries or results.
