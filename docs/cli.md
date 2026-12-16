# CLI reference

The `rentroute` command and `python -m rentroute` run the same CLI. The base
package uses only the Python standard library.

## Commands

```text
rentroute search [options]
rentroute providers [--kind {sources,geocoders,routers}]
rentroute cache clear [--cache-dir DIR]
rentroute --version
```

A bare `rentroute` prints root help and exits 0. Incomplete `search` and `cache`
invocations print the relevant command help to stderr and exit 2.

## Search options

### Location and destinations

| Option | Meaning |
| --- | --- |
| `--location TEXT` | Neighborhood, city, or address for the listing source |
| `--country CODE` | ISO 3166-1 alpha-2 country; required by `idealista` |
| `--destination QUERY` | Destination place query; repeat for one to three destinations |
| `--weight N` | Positive destination weight (default 1); repeat to match `--destination` order |

### Departure

| Option | Meaning |
| --- | --- |
| `--date YYYY-MM-DD` | Future departure date; requires `--tz`; defaults to 09:00 without `--depart` |
| `--depart HH:MM` | Local departure time; requires `--tz` |
| `--tz ZONE` | IANA timezone such as `America/Toronto` |

### Filters

| Option | Meaning |
| --- | --- |
| `--max-rent AMOUNT` | Monthly rent ceiling; requires `--currency` |
| `--currency CODE` | ISO 4217 rent currency |
| `--min-bedrooms N` | Minimum bedrooms; unknown bedrooms are retained |
| `--min-bathrooms N` | Minimum bathrooms; unknown bathrooms are retained |
| `--min-area N` | Minimum area; requires `--area-unit` |
| `--area-unit {sqm,sqft}` | Unit for `--min-area` |
| `--area-display {source,sqm,sqft}` | Area unit in the table; JSON always uses square metres |
| `--property-type TYPE` | Case-insensitive label filter; unknown labels are retained |
| `--keyword KW` | Required keyword; repeatable |
| `--max-commute MIN` | Drop listings with a missing or over-limit commute to any destination |

### Providers and limits

| Option | Meaning |
| --- | --- |
| `--source NAME` | Listing source; default `realtorca` |
| `--source-option KEY=VALUE` | Repeatable source option; prefer environment variables for credentials |
| `--geocoder NAME` | Geocoder; default `transitous` |
| `--geocoder-option KEY=VALUE` | Repeatable geocoder option |
| `--router NAME` | Router; default `transitous` |
| `--router-option KEY=VALUE` | Repeatable router option |
| `--limit N` | Maximum listings selected for routing; default 25 |
| `--max-pages N` | Maximum listing pages fetched; default 2 |
| `--aggregation MODE` | `weighted_mean` (default) or `worst` |
| `--route-call-cap N` | Total route-call cap before cache hits; default 50 |

### Output

| Option | Meaning |
| --- | --- |
| `--json FILE` | Write shared JSON; `-` writes to stdout; display options are ignored |
| `--quiet` | Suppress interactive progress and status reports |
| `--details` | Show stacked records with full addresses, HTTP(S) URLs, route summaries, legs, and coordinates |
| `--no-color` | Disable ANSI color and emphasis without changing layout or text |

### Cache

| Option | Meaning |
| --- | --- |
| `--cache-dir DIR` | Cache directory override |
| `--no-cache` | Disable cache reads and writes |
| `--cache-only` | Use cached results only; make no network calls |

`--no-cache` and `--cache-only` cannot be combined. A route-call budget check
happens before routing: selected listings multiplied by destinations must not
exceed `--route-call-cap`, even if matching cache entries exist.

Valid provider options include `api_key`, `base_url`, and `cache_ttl` for
`realtorca` and `idealista`; `base_url` for the Transitous geocoder; and
`base_url`, `min_interval`, and `cache_ttl` for the Transitous router. Provider
options are strings at the CLI boundary and each provider validates them.

## Examples

```bash
rentroute search \
  --location "Downtown Toronto" \
  --destination "Union Station, Toronto" \
  --max-commute 30 \
  --max-rent 2800 --currency CAD \
  --limit 5
```

```bash
rentroute search \
  --source idealista --country ES --location "Madrid" \
  --destination "Puerta del Sol, Madrid" \
  --limit 5
```

```bash
rentroute search \
  --location "Toronto" \
  --destination "Union Station, Toronto" \
  --destination "Toronto City Hall" \
  --weight 2 --weight 1
```

```bash
rentroute search \
  --location "Toronto" \
  --destination "Union Station, Toronto" \
  --json - --quiet
```

## Credentials

```bash
export REALTYAPI_KEY=rt_your_key
export RENTROUTE_CONTACT=you@example.com
```

`REALTYAPI_KEY` supplies the built-in listing sources. `RENTROUTE_CONTACT` adds
a real contact address or URL to the Transitous User-Agent. `RENTROUTE_CACHE_DIR`
overrides the default cache directory. Prefer local secret storage over shell
history. A missing credential error names the required environment variable and
never prints its value.

## Output and terminal behavior

The wide table shows rank, aggregate score, one column per destination, rent
with a shared currency and period in the header, rooms, area with a shared unit
in the header, and address. Unknown values show as `?`. Confirmed no-route
outcomes show as `none` and failed route outcomes as `error`, with a short
legend only when those states occur. The source, location, destination mapping,
departure context, counts, route-call usage, and attributions appear around the
table.

`--details` shows stacked records with full addresses, HTTP(S) listing URLs,
route summaries, legs, and coordinates. JSON output always contains the complete
versioned result.

The CLI adapts to the terminal automatically:

- A narrow terminal switches from the table to wrapped stacked records.
- Redirected output has no ANSI or OSC sequences, animations, or terminal-width
  truncation.
- `NO_COLOR` disables color; `TERM=dumb` and non-UTF-8 output select safe
  fallbacks. `--no-color` disables color and emphasis for one invocation.
- Remote listing and route text is sanitized before terminal output. Escape
  sequences, control characters, and newlines cannot inject terminal commands or
  fake rows. Only HTTP(S) listing URLs are displayed.
- Interactive stderr uses one transient status line. It is suppressed for
  redirected stderr, `--quiet`, and `TERM=dumb`, and is cleared before output or
  diagnostics.
- Interactive stderr also supports optional Rex-compatible OSC 7501 activity
  reports (`working`, `done`, `error`, and `idle`) with `app=rentroute` for
  terminals that consume them. Other terminals ignore these sequences. They are
  never emitted for JSON output or redirected streams.

Attribution is shown on separate readable lines. `--area-display` changes only
the human-readable unit; JSON always uses normalized square metres.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Command succeeded, including a search with no matching listings |
| 1 | Configuration, provider, output-file, or fatal search failure |
| 2 | Command-line syntax or query usage error |
| 130 | Interruption or cooperative search cancellation |

A closed stdout pipe exits without a traceback. Scripts that need the result
count can inspect JSON rather than relying on the exit code for no matches.

`rentroute providers` lists installed providers and shows metadata or isolated
load errors. `rentroute cache clear` deletes local cached provider outputs.
