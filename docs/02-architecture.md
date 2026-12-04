# 02 — Architecture

Status: Implemented (M0) for the platform and roles; contexts land per the [roadmap](14-roadmap.md).

## Shape

Synitree is a **modular monolith**: one Python package, one container image, several **roles** selected by CLI subcommand ([ADR-0002](adr/0002-modular-monolith-cli-roles.md)). Roles scale independently; module boundaries are Python packages whose dependency rules are checked by import-linter, not network hops ([ADR-0005](adr/0005-hexagonal-architecture-import-linter.md)). PostgreSQL is both the source of truth and the work queue ([ADR-0009](adr/0009-postgres-outbox-and-skip-locked.md)).

## System context (C4 level 1)

```mermaid
flowchart TB
    eng([Integration engineer]) -- configures pairs, inspects deliveries --> sg
    op([Operator]) -- deploys, monitors --> sg
    sg[Synitree]
    sg -- polls · receives webhooks · writes --> a[External system A]
    sg -- polls · receives webhooks · writes --> b[External system B]
    sg -- metrics --> prom[Prometheus]
    sg -- traces --> otel[OTel collector]
```

## Containers (C4 level 2)

```mermaid
flowchart LR
    client([API client]) -->|HTTPS + API key| api
    ext([External system]) -->|signed webhook| api
    subgraph image[synitree image]
        api[serve<br/>public API :8080]
        adm1[admin :9090<br/>/livez /readyz /metrics]
        worker[worker<br/>pollers · planner · delivery · reconciler]
        adm2[admin :9090]
        migrate[migrate<br/>Alembic]
    end
    api -->|synitree_app / synitree_system| pg[(PostgreSQL 17)]
    worker -->|synitree_app / synitree_system| pg
    migrate -->|synitree_owner| pg
    worker -->|SSRF-safe egress| ext2([External systems])
```

| Role | Command | Responsibility | DB role | Scales |
|---|---|---|---|---|
| serve | `synitree serve` | Control-plane REST API, webhook ingestion; admin listener | `synitree_app` (+ `synitree_system` for API-key lookup) | Horizontally, stateless |
| worker | `synitree worker` | Polling ingest, planning, delivery, reconciliation, retention; admin listener | `synitree_app` + `synitree_system` (outbox claim) | Horizontally; coordination by row locks only |
| migrate | `synitree migrate up\|down\|status` | Apply or roll back schema | `synitree_owner` | One-shot |
| healthcheck | `synitree healthcheck` | Exit 0 if the admin listener reports ready (container health checks) | none | n/a |
| version | `synitree version` | Print version, commit and Python version | none | n/a |
| openapi | `synitree openapi` (hidden) | Print the OpenAPI document that is committed as `api/openapi.json` | none | n/a |

The admin listener (`SYNITREE_ADMIN_ADDR`, default `127.0.0.1:9090`) is separate from the public API so probes and metrics are never exposed through the API's ingress, and so a saturated API can still answer health checks.

## Process model

Each role is one asyncio process using structured concurrency ([ADR-0003](adr/0003-python-asyncio-structured-concurrency.md)). `bootstrap/lifecycle.py` supervises a list of services with a `TaskGroup`:

```mermaid
sequenceDiagram
    participant OS
    participant Sup as supervise()
    participant API as HttpService(api)
    participant Adm as HttpService(admin)
    OS->>Sup: SIGTERM
    Sup->>Sup: stop.set()
    Sup-->>API: stop observed → should_exit
    Sup-->>Adm: stop observed → should_exit
    API-->>Sup: drained, returns
    Adm-->>Sup: drained, returns
    Note over Sup: any task still running after<br/>SYNITREE_SHUTDOWN_TIMEOUT → ShutdownTimeoutError
```

Rules:

- Every service implements `run(stop: asyncio.Event)`; the first one to return **or** raise sets `stop`, so the rest drain gracefully.
- A failure in any service cancels the group and the process exits non-zero, letting the orchestrator restart it. There is no partial-health mode.
- uvicorn's own signal handling is disabled (`_SupervisedServer.capture_signals`); the supervisor owns SIGINT/SIGTERM.
- Blocking calls on the event loop are forbidden ([16-engineering-standards.md](16-engineering-standards.md)); CPU-heavy work, if ever needed, goes to a process pool.

## Components (C4 level 3)

```mermaid
flowchart TB
    cli --> bootstrap
    subgraph bootstrap[bootstrap · composition root]
        roles --- services --- lifecycle
    end
    bootstrap --> cp & dp & conn
    subgraph cp[controlplane]
        tenants --> api_keys
        tenants --> connections --> sync_pairs
    end
    subgraph dp[dataplane]
        ingest --> planning
        planning --> identity & mapping & conflicts
        planning --> outbox[(outbox)]
        outbox --> delivery
        reconcile --> planning
    end
    subgraph conn[connectors]
        fake --- gitea --- taiga
    end
    cp & dp & conn --> platform
    subgraph platform
        config --- logging --- db --- http --- telemetry
    end
    platform --> shared[shared kernel]
    conn -.implements.-> sdk[synitree_sdk]
```

| Package | Responsibility | State |
|---|---|---|
| `synitree.cli` | Typer entry point, one subcommand per role | M0 |
| `synitree.bootstrap` | Composition root: builds pools, apps and services; runs roles; supervises lifecycles | M0 |
| `synitree.shared` | Shared kernel, stdlib only: typed ids, `Clock`, domain error hierarchy | M0 |
| `synitree.platform.config` | `Settings` from `SYNITREE_*` env vars, validated at start ([ADR-0020](adr/0020-env-config-pydantic-settings.md)) | M0 |
| `synitree.platform.logging` | structlog JSON/console rendering; stdlib loggers routed through it | M0 |
| `synitree.platform.db` | Pool per DB role, `TenantUnitOfWork`/`SystemUnitOfWork`, Alembic migrations shipped in the package | M0 |
| `synitree.platform.http` | API and admin app factories, RFC 9457 problems, pure-ASGI middleware, probes | M0 |
| `synitree.platform.telemetry` | Prometheus HTTP metrics; tracing in M5 | M0 |
| `synitree.controlplane.*` | Tenants, API keys, connections, sync pairs | M1 |
| `synitree.dataplane.*` | Ingest, planning, identity, mapping, conflicts, outbox, delivery, reconcile | M2–M5 |
| `synitree.connectors.*` | Built-in connectors: `fake`, `gitea`, `taiga` | M2 |
| `synitree_sdk` (separate package) | Connector contract and conformance suite ([ADR-0013](adr/0013-in-process-sdk-entry-points.md)) | M2 |

The internal anatomy of each context (domain → ports → service → repository/api) and the import rules are in [15-code-architecture.md](15-code-architecture.md).

## A change, end to end (target design)

```mermaid
sequenceDiagram
    participant A as System A
    participant W as worker: ingest
    participant P as worker: planner
    participant DB as PostgreSQL
    participant D as worker: delivery
    participant B as System B
    W->>A: poll(cursor)
    A-->>W: changed records
    W->>DB: INSERT change_events, advance cursor (one tx)
    P->>DB: claim change, load identity + base snapshot
    P->>P: map, detect loop/conflict, plan
    P->>DB: INSERT outbox row, mark change planned (one tx)
    D->>DB: claim head-of-line outbox row, take lease + fencing token
    D->>B: upsert(record, idempotency_key)
    B-->>D: id, version
    D->>DB: complete row IF token still current; update identity map + base
```

Each arrow into PostgreSQL is one transaction. A crash between any two steps leaves work that will be retried, never work that is lost ([06-delivery-engine.md](06-delivery-engine.md)).

## Cross-cutting decisions

| Concern | Decision |
|---|---|
| Transactions | Services receive a unit of work; no code obtains a raw connection to a tenant table ([ADR-0007](adr/0007-psycopg-raw-sql-unit-of-work-alembic.md), [ADR-0008](adr/0008-rls-force-three-roles-tenant-uow.md)) |
| Errors | Domain raises `SynitreeError` subclasses; the HTTP edge maps them to RFC 9457 in one place ([04-api.md](04-api.md)) |
| Time | Injected `Clock`; tests use `FakeClock` ([ADR-0021](adr/0021-testing-pytest-hypothesis-testcontainers.md)) |
| Egress | One SSRF-safe `httpx` client for every connector ([ADR-0017](adr/0017-ssrf-safe-egress.md)) |
| Secrets | Envelope encryption with a rotatable keyring ([ADR-0018](adr/0018-envelope-encryption-credentials.md)) |
| Observability | structlog, Prometheus, OpenTelemetry ([ADR-0019](adr/0019-structlog-otel-prometheus.md)) |
