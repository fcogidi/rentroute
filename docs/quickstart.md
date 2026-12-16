# Quickstart

RentRoute requires CPython 3.12 or newer. The base package and CLI use only the
standard library. The optional MCP server installs the `mcp` SDK.

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install rentroute
```

## Configure a real listing source

Both built-in listing sources use a RealtyAPI key. Create a free key at
<https://www.realtyapi.io/> and store it in a local environment variable or
secret manager. Prefer a local secret mechanism over shell history.

```bash
export REALTYAPI_KEY=rt_your_key
export RENTROUTE_CONTACT=you@example.com
```

`REALTYAPI_KEY` is required by `realtorca` and `idealista`. `RENTROUTE_CONTACT`
is included in the Transitous User-Agent contact field; use an address or URL
that actually identifies you. Do not commit keys or `.env` files.

## Canada

```bash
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
listings with unknown or incomparable rent are kept with warnings. The
`realtorca` source fetches Canadian rental pages through RealtyAPI and
Transitous resolves place names and schedules routes. Re-running the same
explicit search uses the local SQLite cache. Add `--details` to see full
addresses, listing URLs, route legs, and coordinates; the default table stays
compact and adapts to narrow terminals.

## Multiple destinations

Repeat `--destination` for up to three destinations. Repeat `--weight` with the
same count to change the weighted mean; weights default to 1.

```bash
rentroute search \
  --location "Toronto" \
  --destination "Union Station, Toronto" \
  --destination "Toronto City Hall" \
  --weight 2 --weight 1 \
  --date 2026-12-20 --depart 09:00 --tz America/Toronto \
  --max-rent 2800 --currency CAD --min-bedrooms 1
```

## Spain, Italy, and Portugal

Spain, Italy, and Portugal are supported through the RealtyAPI Idealista
source. It uses the same `REALTYAPI_KEY`.

```bash
rentroute search \
  --source idealista --country ES --location "Madrid" \
  --destination "Puerta del Sol, Madrid" \
  --limit 5
```

Canada is served by `realtorca`. Spain (ES), Italy (IT), and Portugal (PT) are
served by `idealista`. See [Service policies](services.md) for source coverage
and attribution.

## Machine-readable output

`--json -` writes the shared result schema to stdout. Progress and warnings go
to stderr. When JSON is written to stdout, no table is printed. Display options
such as `--details` and `--no-color` do not change JSON. A search with no
matching listings still succeeds with exit code 0.

```bash
rentroute search --location "Toronto" \
  --destination "Union Station, Toronto" --json - --quiet
```

JSON results validate against
[`schema/result-v1.json`](schema/result-v1.json). The Python library starts at
[Python API](python.md); agent clients start at [MCP setup](mcp.md).
