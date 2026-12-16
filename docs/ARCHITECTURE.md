# RentRoute architecture

## 1. Purpose and drivers

This document describes the structural decisions that are expensive to reverse:
public contracts, process boundaries, provider trust, persistent state, and
deployment. It does not describe implementation details.

The architectural drivers are:

- Developers can embed the same engine used by the CLI and MCP server.
- Providers can be added without changing the core.
- Public behavior is deterministic and testable offline.
- Local execution needs no paid project infrastructure.
- Free third-party limits are respected by design.
- International data keeps its meaning across provider boundaries.

Compatibility guarantees are defined by release metadata and the changelog.
ADR-007 records the decision to begin with an evolving pre-1.0 contract.

## 2. System context

RentRoute runs on a user's machine. It calls one selected listing source per
search and uses external geocoding and routing services. It has no hosted
application tier.

```mermaid
flowchart LR
    User[Developer, CLI user, or MCP client]
    App[RentRoute local process]
    Source[Selected listing API]
    Transit[Geocoding and routing API]
    DB[(Local SQLite cache)]
    Plugin[Trusted provider package]

    User --> App
    App --> Source
    App --> Transit
    App --> DB
    Plugin -. discovered when selected .-> App
```

Third-party APIs belong to their respective operators. Credentials and request
budgets belong to the user. RentRoute never proxies those APIs for other
users.

## 3. Contract boundaries

### 3.1 Public API package

One `rentroute` distribution contains the engine, CLI, built-in providers, and
optional MCP integration.

The public provider-facing surface lives under `rentroute.api`. It contains
normalized models, provider protocols, pipeline entry points, shared-service
contracts, and the provider API version. Top-level `rentroute` exports the
documented embedding conveniences, including `Hunter` and query models.

Other modules are internal and may change without compatibility promises.

### 3.2 Dependency rule

Dependencies point inward:

```text
CLI and MCP composition roots
              │
              ▼
      Hunter / public models
              │
              ▼
        provider protocols
              ▲
              │
   built-in and external providers
```

The engine depends on contracts, not concrete providers. Providers implement
those contracts and may use shared HTTP, cache, clock, and pacing services.
Provider-specific response formats, defaults, and filters stay inside the
provider.

### 3.3 Composition roots

The CLI, MCP server, and embedding application are composition roots. They:

- Read explicit local configuration.
- Discover and construct providers.
- Supply shared services and credentials.
- Invoke the engine.
- Translate results and expected errors for their interface.

The public API does not read process globals or perform import-time I/O.

## 4. Runtime architecture

All public provider protocols and the pipeline are synchronous. A `Hunter`
runs one search at a time. Callers that need nonblocking user interfaces run
the search in a worker thread.

```mermaid
flowchart TD
    Q[Validate query, departure, and route budget]
    F[Fetch from one listing source]
    L[Filter and select candidates]
    G[Resolve required destinations]
    R[Route sequentially, using cache when allowed]
    S[Score, apply commute constraints, and rank]
    O[Return normalized results and structured issues]

    Q --> F --> L --> G --> R --> S --> O
```

Cancellation is cooperative. The engine checks a thread-safe cancellation
signal before each new route call and after a blocking operation returns. It
does not claim to abort an active third-party socket.

A search owns its provider instances and cancellation state. Separate
concurrent searches use separate `Hunter` instances. Process-wide services
coordinate shared caches and endpoint pacing.

Progress is observational. Listeners receive events but cannot alter ranking
or provider behavior.

## 5. Provider architecture

### 5.1 Direct construction

Python callers construct providers with typed arguments and inject them into
`Hunter`. This is the simplest extension path and needs no registration.

### 5.2 Discovered construction

Entry points resolve to provider factories. A factory receives a
`ProviderContext` and provider-specific keyword options.

`ProviderContext` contains shared synchronous services:

- HTTP transport.
- Cache store.
- Clock and sleeper.
- Endpoint pacing.
- User-agent metadata.
- Provider API version negotiation.

Credentials travel only in explicit provider options. The context does not
read environment variables or collect secrets implicitly.

Typed constructors serve Python callers. String `key=value` options exist only
at the CLI boundary. Each provider validates and converts its own options.

### 5.3 Trust and loading

Providers are trusted in-process code. There is no sandbox. They receive the
same filesystem, network, environment, and credential access as the host.

Discovery reads distribution metadata without importing every provider. Code
loads only when its metadata is requested or the provider is selected. Loading
and validation errors are isolated per provider and become actionable errors
when that provider is used.

## 6. State and data ownership

| Data | Owner and lifetime |
| --- | --- |
| Query and provider options | Caller-supplied; live for one search |
| Normalized public models | Produced by providers and the engine; safe for downstream use |
| Raw upstream responses | Provider-local and short-lived; used for mapping and fixtures |
| Cached values | Normalized provider outputs with provider-owned keys and TTL rules |
| Credentials | Composition root and intended provider only; excluded from logs, results, and caches |
| Public JSON | A separately versioned serialization of normalized results |

One SQLite database per configured cache directory stores provider-namespaced
entries. Providers decide what is cacheable and when it expires. SQLite owns
transactions and concurrent local access. Cache payload schemas are versioned
independently of the public result schema.

The engine does not persist searches or maintain accounts. Cached normalized
values replace raw upstream responses; raw payloads are not retained by
default.

## 7. Deployment

The CLI is a finite local process. MCP is a local server process, normally
using stdio. Neither requires a network listener.

Multiple local processes may share the SQLite cache. Request pacing is scoped
to one process and one router endpoint. RentRoute does not attempt distributed
rate limiting across machines or independent processes.

The base installation uses only the Python standard library. Optional
integrations install their dependencies explicitly. There are no HTTP API or
TUI deployment units.

## 8. Architecture decisions

### ADR-001: Synchronous public contracts

**Decision.** Use synchronous providers and sequential searches.

**Rationale.** The initial workload is local and paced. Async would add
transport, event-loop, cancellation, and shared-state complexity without
improving normal Transitous throughput.

**Consequences.** Calls block their caller. Worker threads are the supported
way to keep a UI responsive. A convenience async wrapper can later offload a
whole search, but true concurrent provider calls require a new contract and a
compatibility decision.

### ADR-002: One distribution with a narrow public namespace

**Decision.** Ship one distribution and expose provider contracts through
`rentroute.api`.

**Rationale.** A separate contracts package would add release and compatibility
work before external consumers demonstrate a need.

**Consequences.** Provider authors install the full base distribution, which
has no third-party runtime dependencies. A later package split must preserve
the public import paths.

### ADR-003: Trusted, lazily loaded plugins

**Decision.** Discover providers through entry points and execute them in
process without isolation.

**Rationale.** This is Python's standard plugin model and avoids inventing an
RPC protocol for trusted developer extensions.

**Consequences.** A malicious provider has host-process privileges. Users must
install only trusted providers. Untrusted plugins would require a different
process and credential architecture.

### ADR-004: SQLite for normalized cache data

**Decision.** Use SQLite rather than hand-managed JSON cache files.

**Rationale.** Local CLI and MCP processes can share a cache. SQLite supplies
transactions and concurrent access through the standard library.

**Consequences.** The cache is not a human-editable JSON document. Migrations
and provider payload versions are required. Normalized entries avoid retaining
raw upstream responses by default.

### ADR-005: One listing source per search

**Decision.** Do not federate sources inside a query.

**Rationale.** Federation would require deduplication, source-priority rules,
multi-key configuration, and partial-source semantics before the product needs
them.

**Consequences.** Callers merge normalized results when they need several
sources. RentRoute does not define cross-source identity or precedence.

### ADR-006: Explicit composition-root configuration

**Decision.** Construct shared services at the outer boundary and inject them.

**Rationale.** Hidden configuration and import-time I/O make embedding and
offline tests unreliable.

**Consequences.** Providers have more constructor arguments, but downstream
callers can replace HTTP, cache, time, and pacing behavior without patching
module globals.

### ADR-007: Evolving pre-1.0 contracts

**Decision.** Use the pre-1.0 release line to validate public contracts with
real consumers before declaring them stable.

**Rationale.** Provider and JSON contracts are expensive to freeze before an
external implementation proves them.

**Consequences.** Early releases may require migrations under the documented
0.x policy. Declaring 1.0 is a separate release decision.

## 9. Accepted tradeoffs and risks

| Tradeoff or risk | Response |
| --- | --- |
| Searches block their callers | Document worker-thread execution; revisit concurrent contracts only with consumer evidence |
| Trusted plugins can misuse credentials | Document trust and least-privilege credential configuration; do not imply isolation |
| Cached payloads become incompatible | Version provider payloads and test cache migrations and invalid-entry recovery |
| Public contracts need correction before 1.0 | Use pre-release consumers, explicit changelogs, and migration notes |
| External coverage and API policy vary | Keep providers replaceable and verify supported sources at release |
| Callers need multi-source merging | Expose normalized models and leave identity policy to the caller |

## 10. Document maintenance

Update this document only when a decision or boundary changes:

- A public model or provider protocol changes meaning.
- A process, trust, persistence, distribution, or deployment boundary changes.
- Configuration or a runtime dependency moves across a boundary.
- A decision is superseded.

Do not update it for parser changes, new fixtures, helper refactors, test
counts, release numbers, or provider-specific response fields.
