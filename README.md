# Synitree

A multi-tenant, bidirectional record-sync engine with honest delivery guarantees.

Synitree keeps records consistent between independent systems: an issue tracker and a project board, a CRM and a contacts store. It ingests changes by polling or webhooks, maps them across schemas, resolves conflicts with a three-way merge, and delivers them through a transactional outbox with retries, leases and fencing tokens. Delivery is at-least-once with idempotent writes, so outcomes are effectively-once. It never claims exactly-once.

> **Status:** M0 (foundation) is done. M1 (control-plane API) is next. See the [roadmap](docs/14-roadmap.md).

## Architecture

```mermaid
flowchart LR
    client([API client]) -->|API key| serve
    ext([External system]) -->|signed webhook| serve
    subgraph synitree [one Python package, many roles]
        serve[serve<br/>control-plane API]
        worker[worker<br/>ingest · plan · deliver · reconcile]
        migrate[migrate]
    end
    serve --> pg[(PostgreSQL<br/>state + outbox)]
    worker --> pg
    migrate --> pg
    worker -->|SSRF-safe egress| sys([External systems])
```

- **PostgreSQL is the source of truth and the queue.** State changes and the work they cause commit in one transaction; workers claim with `FOR UPDATE SKIP LOCKED`.
- **Tenants are isolated by row-level security** with `FORCE`, three database roles, and a `TenantUnitOfWork` that makes an unscoped query see zero rows.
- **Hexagonal architecture per bounded context**, with the layering enforced in CI by import-linter.

Read [02 — Architecture](docs/02-architecture.md) and [15 — Code architecture](docs/15-code-architecture.md) first.

## Quick start

Requires Python 3.14, [uv](https://docs.astral.sh/uv/) and Docker.

```sh
make setup      # uv sync + git hooks
make up         # PostgreSQL 17 on 127.0.0.1:5432
make migrate    # apply schema as synitree_owner
make serve      # API on :8080, probes and metrics on :9090
make test       # unit, integration (testcontainers) and e2e, with coverage
```

Or run the whole stack in containers:

```sh
docker compose -f deploy/compose.yaml --profile app up --build
curl 127.0.0.1:9090/readyz
```

## Stack

| Concern | Choice |
|---|---|
| Runtime | Python 3.14, asyncio structured concurrency |
| API | FastAPI + Pydantic v2; OpenAPI snapshot in `api/openapi.json` |
| Database | PostgreSQL 17, psycopg 3 (async) with raw SQL, Alembic |
| Observability | structlog, Prometheus, OpenTelemetry (M5) |
| Quality | ruff, mypy `--strict`, import-linter, deptry, pip-audit |
| Tests | pytest, hypothesis, testcontainers, respx |

## Repository map

```
src/synitree/           the application (cli, bootstrap, shared, platform, controlplane, dataplane, connectors)
packages/synitree-sdk/  the public connector SDK
tests/                  unit · integration · e2e · chaos · contract
docs/                   design docs 00–16 and ADRs 0001–0022
deploy/                 compose file and database roles
```

## Documentation

| | |
|---|---|
| [00 Vision](docs/00-vision.md) · [01 Requirements](docs/01-requirements.md) | What and why |
| [02 Architecture](docs/02-architecture.md) · [03 Data model](docs/03-data-model.md) · [04 API](docs/04-api.md) | Structure |
| [05 Sync semantics](docs/05-sync-semantics.md) · [06 Delivery engine](docs/06-delivery-engine.md) · [07 Connector SDK](docs/07-connector-sdk.md) · [08 Mapping](docs/08-mapping-spec.md) | How syncing works |
| [09 Multitenancy](docs/09-multitenancy.md) · [10 Threat model](docs/10-threat-model.md) | Isolation and security |
| [11 Observability](docs/11-observability.md) · [12 Testing](docs/12-testing-strategy.md) · [13 Operations](docs/13-operations.md) | Running it |
| [14 Roadmap](docs/14-roadmap.md) · [15 Code architecture](docs/15-code-architecture.md) · [16 Engineering standards](docs/16-engineering-standards.md) | Building it |
| [ADRs](docs/adr/README.md) | Every significant decision, with alternatives |

## License

[AGPL-3.0-only](LICENSE).
