# RentRoute

RentRoute ranks rental listings by scheduled door-to-door public-transit commute
time. It provides a Python API, a local CLI, and an optional local MCP server.
You run it with your own third-party API credentials. It has no hosted service,
analytics, or paid project infrastructure.

## Start here

- [Quickstart](quickstart.md): install RentRoute and run a real-source search.
- [CLI reference](cli.md): search options, table output, JSON export, exit codes.
- [Python API](python.md): embedding, constructor injection, and built-in providers.
- [MCP setup](mcp.md): local client configuration, trusted server options, and the three tools.
- [Provider authoring](providers.md): protocols, metadata, entry points, trust.
- [JSON schema and versioning](schema.md): result v1 fields and compatibility.
- [Time, cache, budget, and failures](behavior.md): behavior callers can rely on.
- [Market coverage, attribution, and service policies](services.md).
- [Architecture](ARCHITECTURE.md).
- [Recorded static demonstration](https://rentroute.github.io/rentroute/showcase/).

## Scope

RentRoute searches one listing source at a time. It keeps original currencies and
rent periods, represents area in canonical square metres, and treats missing
values as unknown. Commute durations are scheduled estimates from public-transit
schedules; they are not live traffic, delay, or arrival predictions.
