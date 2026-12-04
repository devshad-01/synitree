# 15 — Code architecture

Status: Implemented (M0) for the layers, composition root, shared kernel, platform adapters and top-level contracts; per-context modules land from M1

This document is the map of the code: where things live, which way dependencies point, which patterns are used and why, and the constraints discovered while building M0. Decisions behind it: [ADR-0002](adr/0002-modular-monolith-cli-roles.md), [ADR-0003](adr/0003-python-asyncio-structured-concurrency.md), [ADR-0005](adr/0005-hexagonal-architecture-import-linter.md).

## Shape

A modular monolith: one package, `synitree`, run in different roles by CLI subcommands. Inside it, each **bounded context** is a hexagon: pure domain logic in the middle, ports declared by the application layer, adapters on the outside.

```mermaid
flowchart TB
    cli["cli.py<br/>Typer: serve · worker · migrate · healthcheck · version"]
    boot["bootstrap/<br/>composition root"]
    subgraph contexts
        cp["controlplane/<br/>tenants · api_keys · connections · sync_pairs"]
        dp["dataplane/<br/>ingest · planning · identity · mapping · conflicts · outbox · delivery · reconcile"]
        conn["connectors/<br/>fake · gitea · taiga"]
    end
    plat["platform/<br/>config · logging · db · http · telemetry · (crypto · egress)"]
    shared["shared/<br/>ids · clock · errors"]
    sdk["synitree_sdk<br/>(separate package)"]
    cli --> boot --> contexts --> plat --> shared
    conn --> sdk
```

Arrows are allowed import directions. Everything else is a build failure.

## Repository layout

```
src/synitree/
├── cli.py                   # entry point; the only importer of bootstrap
├── bootstrap/               # composition root
│   ├── roles.py             # serve(), worker(), migrate_*(), openapi_document()
│   ├── services.py          # HttpService (uvicorn), IdleWorker
│   ├── lifecycle.py         # supervise(), signal handling
│   └── build_info.py
├── shared/                  # shared kernel, standard library only
│   ├── ids.py               # TenantId = NewType("TenantId", UUID)
│   ├── clock.py             # Clock protocol, SystemClock, FakeClock
│   └── errors.py            # SynitreeError → NotFoundError, ConflictError, …
├── platform/                # infrastructure adapters shared by contexts
│   ├── config.py            # Settings (pydantic-settings)
│   ├── logging.py           # structlog setup
│   ├── db/                  # pools.py, unit_of_work.py, migrator.py, migrations/
│   ├── http/                # app_factory.py, middleware.py, problems.py, health.py
│   └── telemetry/           # metrics.py
├── controlplane/<context>/  # see "Anatomy of a context"
├── dataplane/<context>/
└── connectors/<name>/
packages/synitree-sdk/src/synitree_sdk/   # public connector contract (ADR-0004, ADR-0013)
```

Migrations live in `platform/db/migrations/` rather than a top-level folder so they ship in the wheel and the container: `synitree migrate` needs no source checkout.

## Anatomy of a context

Every context from M1 onwards has the same six modules. The names are fixed so a reader knows where to look in any context.

| Module | Layer | Contains | May import |
|---|---|---|---|
| `domain.py` | Domain | Frozen `@dataclass(slots=True)` entities and value objects, `StrEnum` states, invariants as methods | stdlib, `synitree.shared` |
| `ports.py` | Application | `typing.Protocol` interfaces the service needs (`ConnectionRepository`, `Clock`, `CredentialCipher`) | `domain`, `shared` |
| `service.py` | Application | Use cases. Takes ports in its constructor, opens a unit of work, enforces business rules, raises domain errors | `domain`, `ports`, `shared` |
| `repository.py` | Adapter | psycopg implementation of the repository port: raw SQL, `class_row` mapping into domain objects | `domain`, `platform.db` |
| `schemas.py` | Adapter | Pydantic request/response DTOs and their mapping to and from domain objects | `domain`, pydantic |
| `api.py` | Adapter | Thin FastAPI router: parse, call the service, map the result. No business logic | `service`, `schemas`, `platform.http` |

Two rules carry most of the weight:

- **Ports are declared by the consumer.** `service.py` says what it needs; `repository.py` happens to satisfy it structurally. The service never imports psycopg, and tests pass an in-memory fake.
- **Pydantic stays at the edges.** Domain objects are plain dataclasses, so business rules don't depend on a serialisation library and validation means one thing in one place.

## Enforced boundaries

import-linter runs in CI and pre-commit. Contracts in `pyproject.toml` today:

| Contract | Type | Rule |
|---|---|---|
| Top-level layers | layers | `cli` > `bootstrap` > `controlplane` \| `dataplane` \| `connectors` > `platform` > `shared`. Lower layers never import higher ones, and the three context groups are independent of each other |
| The SDK stands alone | forbidden | `synitree_sdk` imports nothing from `synitree` |
| The shared kernel depends on nothing third-party | forbidden | `synitree.shared` can't import FastAPI, Starlette, Pydantic, psycopg, httpx, structlog or uvicorn |
| Layers inside every control-plane context | layers, exhaustive | `api` > `schemas` > `repository` \| `service` > `ports` > `domain` in `tenants`, `api_keys`, `connections` and `sync_pairs`. A service can't reach its repository, and a repository can't call its service |
| Domain and use cases stay free of frameworks and infrastructure | forbidden | `domain`, `ports` and `service` modules can't import FastAPI, Starlette, Pydantic, psycopg, httpx or `synitree.platform` |

Each contract was checked against planted violations (a service importing psycopg, a domain importing its service) to make sure it actually fails. Contexts in the same plane may use each other's domain and adapters where a use case spans them (tenant provisioning writes the first API key in the same transaction). Independence between `controlplane` and `dataplane` means the data plane reads control-plane facts (a sync pair's mapping, a connection's credentials) through its own ports, implemented by its own repositories against the same tables.

## Composition root

`bootstrap/` is the only place that knows concrete classes. Each role builds exactly what it needs:

- `roles.serve()` requires `SYNITREE_DATABASE_URL`, builds the `Database` pools, the metrics registry, the API app and the admin app, and supervises two `HttpService`s.
- `roles.worker()` requires the app and system DSNs, and supervises the data-plane loops (an `IdleWorker` placeholder until M2) plus the admin listener.
- `roles.migrate_*()` call Alembic programmatically with the owner DSN.

There is no DI container. Constructors take their dependencies, the composition root passes them, and FastAPI's `Depends` is used only at the HTTP edge to reach services the root created.

### Supervision

`lifecycle.supervise(services, stop, shutdown_timeout)` is structured concurrency on `asyncio.TaskGroup`:

```mermaid
sequenceDiagram
    participant Sig as SIGTERM
    participant Sup as supervise()
    participant A as api HttpService
    participant B as admin HttpService
    participant D as deadline task
    Sup->>A: run(stop)
    Sup->>B: run(stop)
    Sup->>D: wait for stop
    Sig->>Sup: stop.set()
    A-->>Sup: drained, returns
    B-->>Sup: drained, returns
    D-->>Sup: all done before deadline, returns
```

- Every service receives the same `stop` event and must return promptly once it is set.
- The first service to return **or** raise sets `stop`, so a crashed API server takes the admin server down with it rather than leaving a half-alive process.
- A deadline task waits for `stop`, then gives services `shutdown_timeout` seconds; stragglers are cancelled and `ShutdownTimeoutError` is raised.
- Exceptions surface as an `ExceptionGroup`; outer cancellation propagates unchanged.

`HttpService` wraps a `uvicorn.Server` subclass whose `capture_signals()` is a no-op, so the supervisor, not each server, owns SIGINT and SIGTERM. It sets `server.should_exit` when `stop` fires and converts uvicorn's `sys.exit()` on bind failure into an ordinary exception.

## Patterns

| Pattern | Where | Why |
|---|---|---|
| **Ports and adapters** | Every context | Domain and use cases are testable without a database or a web server |
| **Repository** | `<context>/repository.py` | One place per aggregate for SQL; services speak in domain objects |
| **Unit of Work** | `platform/db/unit_of_work.py` | A transaction and its tenant scope are one object; `TenantUnitOfWork` sets `app.tenant_id` transaction-locally, `SystemUnitOfWork` is the narrow cross-tenant path ([ADR-0007](adr/0007-psycopg-raw-sql-unit-of-work-alembic.md), [ADR-0008](adr/0008-rls-force-three-roles-tenant-uow.md)) |
| **Service layer** | `<context>/service.py` | Use cases are named, transactional and reused by API and workers alike |
| **Composition root** | `bootstrap/` | Wiring is explicit, readable and swappable in tests |
| **Transactional outbox** | `dataplane/outbox` (M2) | The decision to write and the write intent commit atomically with the state that caused them ([ADR-0009](adr/0009-postgres-outbox-and-skip-locked.md)) |
| **State machine** | `dataplane/delivery` (M3) | Delivery states (`pending → leased → delivered \| retry_wait \| dead`) and their legal transitions are explicit; illegal transitions raise instead of corrupting rows |
| **Strategy** | `dataplane/conflicts` (M4) | Conflict policies (last-writer-wins, field-level merge, manual) share one interface and are chosen per sync pair |
| **Registry via entry points** | `connectors/`, SDK (M2) | Connectors register under the `synitree.connectors` entry-point group; the engine discovers them without importing them by name ([ADR-0013](adr/0013-in-process-sdk-entry-points.md)) |
| **Pure-ASGI middleware** | `platform/http/middleware.py` | `BaseHTTPMiddleware` buffers bodies and runs the app in a separate task, which breaks contextvars and streaming; plain ASGI callables don't |

## Request path

```mermaid
sequenceDiagram
    participant C as Client
    participant RC as RequestContextMiddleware
    participant AL as AccessLogMiddleware
    participant BL as BodyLimitMiddleware
    participant R as Router (api.py)
    participant S as Service
    participant U as TenantUnitOfWork
    participant Repo as Repository
    C->>RC: HTTP request
    RC->>RC: bind request_id in contextvars
    RC->>AL: forward
    AL->>BL: forward, start timer
    BL->>R: forward, count body bytes
    R->>S: validated DTO → domain call
    S->>U: async with TenantUnitOfWork(pool, tenant_id)
    U->>Repo: connection with app.tenant_id set
    Repo-->>S: domain objects
    S-->>R: result or SynitreeError
    R-->>AL: response (problems.py maps errors to RFC 9457)
    AL->>AL: log + metrics by route template
    AL-->>RC: response
    RC-->>C: response + X-Request-ID
```

1. **RequestContextMiddleware** (outermost) accepts a safe `X-Request-ID` or makes one, binds it in structlog contextvars and echoes it. If anything below raises before a response starts, it logs the traceback and returns a `500` problem with no internal detail.
2. **AccessLogMiddleware** times the request and, after routing, reads the matched route template from the scope for logs and metrics.
3. **BodyLimitMiddleware** rejects an over-limit `Content-Length` immediately and counts streamed bytes for bodies without one.
4. The **router** validates input into Pydantic DTOs; failures become `422 validation_failed` with field locations.
5. The **service** runs the use case inside a **unit of work**; the **repository** executes SQL under RLS.
6. Domain errors (`NotFoundError`, `ConflictError`, …) are mapped to status codes in exactly one place, `problems.py`.

## Constraints found while building M0

These looked like details and turned out to be traps. Each is now handled in code and recorded here so it isn't rediscovered.

| Constraint | Consequence in the code |
|---|---|
| FastAPI 0.165 includes routers **lazily**: the matched route in the ASGI scope carries only the router's own path, not the prefix passed to `include_router` | Every context router declares its full prefix (`APIRouter(prefix="/v1/connections")`); `create_api_app` rejects routers whose prefix doesn't start with `/v1`, so metrics never lose part of the route template |
| pydantic-settings JSON-decodes environment values for complex field types, including dataclasses | Dataclass-typed settings (`ListenAddress`, `EncryptionKey` tuples) are annotated `NoDecode` and parsed by `mode="before"` validators |
| FastAPI converts any exception raised while reading a body into `400`, **except** `HTTPException` | The streamed-body limit raises `HTTPException(413)`, which FastAPI re-raises and `problems.py` renders as `body_too_large` |
| uvicorn installs its own SIGINT/SIGTERM handlers in `serve()` and calls `sys.exit()` when it can't bind | `HttpService` uses a subclass with a no-op `capture_signals()` and turns `SystemExit` into `RuntimeError` |
| Console scripts in a virtualenv hard-code the interpreter path | The Docker build stage creates the venv at `/app`, the same path the runtime stage copies it to |
| `alembic.ini` would tie migrations to a source checkout | `migrator.py` configures Alembic programmatically with `script_location = "synitree.platform.db:migrations"` |
