# Security policy

## Supported versions

Security fixes target the latest released version of RentRoute. The 0.1.x line
is the current supported line.

## Reporting a vulnerability

Report suspected vulnerabilities privately through GitHub Security Advisories:

<https://github.com/rentroute/rentroute/security/advisories/new>

Include the affected version, reproduction steps, and the impact. Do not open a
public issue for a vulnerability report.

## Security model

RentRoute runs locally. Third-party providers are trusted in-process code and
receive the local process's credentials, network, and filesystem access. Install
only providers you trust.

Credentials are explicit provider options at the CLI, MCP, or Python boundary.
They are not written to result JSON, cache keys, cache payloads, or logs. The
HTTP error path redacts sensitive query values and credential header values.
RentRoute does not include telemetry or analytics.

## Secrets in configuration

Prefer a local secret mechanism over shell history. The built-in sources read
`REALTYAPI_KEY` for RealtyAPI. Set `RENTROUTE_CONTACT` to a real contact address
or URL so Transitous requests identify the application's operator.
