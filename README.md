<h1 align="center">Synitree</h1>

<p align="center">
  <strong>A multi-tenant engine that keeps records in sync between independent systems, with delivery guarantees it can prove.</strong>
</p>

<p align="center">
  <a href="https://github.com/devshad-01/synitree/actions/workflows/ci.yml"><img src="https://github.com/devshad-01/synitree/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.14-3776AB?logo=python&logoColor=white" alt="Python 3.14">
  <img src="https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL 17">
  <img src="https://img.shields.io/badge/types-mypy%20--strict-2A6DB2" alt="mypy strict">
  <img src="https://img.shields.io/badge/coverage-94%25-brightgreen" alt="Coverage 94%">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="AGPL-3.0"></a>
</p>

---

Teams run many tools that hold the same data: issues in one tracker, stories on another board, contacts in a CRM and a mailing list. Keeping them consistent is a distributed-systems problem. Networks fail halfway through a write, both sides edit the same record, webhooks get lost, and one noisy customer can starve the rest.

**Synitree** is a backend service that solves this generically. You connect two systems, describe how their records map, and it captures changes on both sides, resolves conflicts, and delivers updates through a transactional outbox. Delivery is at-least-once with idempotent writes, so the outcome is effectively-once, and Synitree never claims more than it can prove.

> **Status:** the foundation and the full control-plane API are built and tested; the sync engine is next. See [what works today](#status).

## Engineering highlights

| | What | Where to look |
|---|---|---|
| 🔒 | **Tenant isolation enforced by PostgreSQL, not by remembering a `WHERE`.** Row-level security with `FORCE`, three database roles, and a unit of work that scopes each transaction. An unscoped query sees zero rows, the scope can't leak between pooled connections, and composite foreign keys stop even a reference from crossing tenants | [migration](src/synitree/platform/db/migrations/versions/0001_tenants.py) · [unit of work](src/synitree/platform/db/unit_of_work.py) · [isolation tests](tests/integration/test_tenant_isolation.py) · [composite FK](src/synitree/platform/db/migrations/versions/0004_sync_pairs.py) |
| 🔐 | **Envelope encryption for third-party credentials.** AES-256-GCM with a fresh key per secret, wrapped by a rotating keyring. Each ciphertext is bound to its tenant and row, so a blob copied anywhere else won't decrypt | [envelope.py](src/synitree/platform/crypto/envelope.py) · [tests](tests/unit/test_envelope.py) |
| 🛡️ | **SSRF defence for customer-supplied URLs.** Every address a host resolves to is checked: private ranges, cloud metadata, IPv4-mapped IPv6, 6to4, Teredo, and numeric tricks like `https://2130706433/` | [policy.py](src/synitree/platform/egress/policy.py) · [tests](tests/unit/test_egress.py) |
| 🔁 | **Optimistic concurrency over HTTP.** `ETag` / `If-Match` on every mutable resource: 428 without a version, 412 on a stale one | [concurrency.py](src/synitree/platform/http/concurrency.py) |
| 🧱 | **Hexagonal architecture, checked in CI.** Each bounded context splits into domain, ports, service and adapters, and import-linter fails the build if a layer reaches the wrong way | [code architecture](docs/15-code-architecture.md) · [contracts](pyproject.toml) |
| ⚙️ | **Structured concurrency and graceful shutdown.** One supervisor runs the API, admin and worker loops on `asyncio.TaskGroup`, with a shared stop signal and a shutdown deadline. An end-to-end test runs the real process and sends it SIGTERM | [lifecycle.py](src/synitree/bootstrap/lifecycle.py) · [e2e test](tests/e2e/test_serve.py) |
| 📜 | **A contract you can diff.** The OpenAPI 3.1 document is committed and a test fails when the code drifts from it. Every error is RFC 9457 `problem+json` with a stable `code` and the request id | [openapi.json](api/openapi.json) · [problems.py](src/synitree/platform/http/problems.py) |

Designed but not built yet: a Postgres outbox with `SKIP LOCKED` claiming, lease fencing tokens against zombie workers, three-way merge for conflicting edits, layered loop prevention, and a chaos harness that must pass 1,000 randomised fault runs. See [sync semantics](docs/05-sync-semantics.md) and the [delivery engine](docs/06-delivery-engine.md).

## Architecture

```mermaid
flowchart LR
    client([API client]) -->|Bearer API key| serve
    ext([External system]) -->|signed webhook| serve
    subgraph synitree [Synitree: one package, several roles]
        serve[serve<br/>control-plane API]
        worker[worker<br/>ingest · plan · deliver · reconcile]
        migrate[migrate]
    end
    serve --> pg[(PostgreSQL 17<br/>state + outbox + RLS)]
    worker --> pg
    migrate --> pg
    worker -->|SSRF-safe egress| sys([External systems])
```

PostgreSQL is both the source of truth and the queue: a state change and the work it causes commit in one transaction. The service is a modular monolith, so roles scale independently without network hops between components. Every significant decision is recorded with its alternatives in [22 ADRs](docs/adr/README.md).

## Try it in two minutes

Requires Docker.

```sh
git clone https://github.com/devshad-01/synitree && cd synitree
docker compose -f deploy/compose.yaml --profile app up --build -d --wait
```

Create a tenant as the operator. Its first API key comes back once:

```sh
curl -s -X POST localhost:8080/v1/tenants \
  -H "Authorization: Bearer dev-operator-token-not-for-production" \
  -H "Content-Type: application/json" -d '{"name": "acme"}'
```

```json
{
  "tenant":  { "id": "01a24128-f1b5-737a-a597-fdd6df9d7b90", "name": "acme", "created_at": "2026-12-04T13:05:32.085080Z" },
  "api_key": { "id": "01a24128-f1b5-737a-a597-fdd769d03aee", "name": "default", "prefix": "b67915266f63", "token": "stk_b67915266f63_…" }
}
```

Register a connection. The credentials are encrypted before they reach the database and never come back:

```sh
KEY="stk_…"   # the token from the response above
curl -si -X POST localhost:8080/v1/connections -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" \
  -d '{"name": "gitea", "connector": "gitea", "base_url": "https://gitea.com", "credentials": {"token": "s3cret"}}'
```

```http
HTTP/1.1 201 Created
location: /v1/connections/01a24129-2279-7198-b2cb-cff6cb67a285
etag: "1"
```

Some of the guarantees, from that same session:

| Request | Response |
|---|---|
| A connection pointing at `https://169.254.169.254` (cloud metadata) | `422` · `base_url resolves to a blocked address (link_local)` |
| `PATCH` without `If-Match` | `428 Precondition Required` |
| `PATCH` with `If-Match: "1"` | `200 OK` · `etag: "2"` |
| Another tenant's key reading that connection | `404 Not Found`, so it can't even confirm the connection exists |
| A forged API key | `401` · `invalid credentials`: the same answer for unknown, wrong and revoked keys |
| The `credentials` column in PostgreSQL | `011e6ba6df6158ed2d3ea33c87a8a71d54e0…`, ciphertext only |

Interactive API docs are at <http://localhost:8080/docs>, probes at `:9090/livez` and `/readyz`, and Prometheus metrics at `:9090/metrics`.

## Quality bar

Every push runs the same gate as `make ci`:

| Check | Tool |
|---|---|
| Lint and format | ruff (with the `ASYNC`, `S` security, `B`, `PT` and `PL` rule sets) |
| Types | mypy `--strict`, over tests too |
| Architecture | import-linter layer contracts |
| Dependencies | deptry (unused or undeclared) and pip-audit (known CVEs) |
| Tests | 200+ tests: unit, integration against real PostgreSQL 17 (testcontainers), end-to-end on the real process; 94% branch coverage, gate at 85% |
| Image | multi-stage, non-root container build |

Tests run against the same database roles and security policies as production, because RLS can't be meaningfully tested with mocks or SQLite.

## Status

- [x] **Foundation:** CLI roles, supervisor, config, structured logging, Postgres roles and RLS, migrations, HTTP edge, probes, metrics, CI
- [x] **Tenants and API keys:** operator provisioning, hashed bearer keys, revocation
- [x] **Connections:** encrypted credentials, SSRF-checked URLs, optimistic concurrency
- [x] **Sync pairs:** validated mappings, pause and resume, same-tenant references enforced by composite foreign keys
- [x] **Rate limits:** per key and per tenant, `429` with `Retry-After` and IETF `RateLimit` headers
- [ ] **One-way sync:** connector SDK, polling, identity map, outbox delivery (Gitea → Taiga)
- [ ] **Reliability:** leases, fencing, retries, dead-letter queue, chaos harness
- [ ] **Two-way sync:** webhooks, loop prevention, three-way merge
- [ ] **Reconciliation, observability and load tests**

Full plan with measurable exit criteria: [roadmap](docs/14-roadmap.md).

## Tech stack

**Python 3.14** · asyncio · **FastAPI** · Pydantic v2 · **PostgreSQL 17** · psycopg 3 (raw SQL) · Alembic · `cryptography` · structlog · Prometheus · Typer · uv · pytest · hypothesis · testcontainers · Docker · GitHub Actions

## Local development

```sh
make setup   # uv sync + pre-commit hooks
make up      # PostgreSQL on 127.0.0.1:5432
make migrate
make serve   # API :8080, admin :9090
make ci      # the full quality gate
```

## Documentation

| Read this for | Docs |
|---|---|
| What and why | [Vision](docs/00-vision.md) · [Requirements](docs/01-requirements.md) |
| How it fits together | [Architecture](docs/02-architecture.md) · [Code architecture](docs/15-code-architecture.md) · [Data model](docs/03-data-model.md) · [API](docs/04-api.md) |
| How syncing works | [Sync semantics](docs/05-sync-semantics.md) · [Delivery engine](docs/06-delivery-engine.md) · [Connector SDK](docs/07-connector-sdk.md) · [Mapping](docs/08-mapping-spec.md) |
| Security and isolation | [Multitenancy](docs/09-multitenancy.md) · [Threat model](docs/10-threat-model.md) |
| Running it | [Observability](docs/11-observability.md) · [Testing strategy](docs/12-testing-strategy.md) · [Operations](docs/13-operations.md) |
| Decisions | [Architecture decision records](docs/adr/README.md) |

## Author

Built by **Shadrack Mutinda** ([@devshad-01](https://github.com/devshad-01)), a backend engineer focused on distributed systems, data correctness and secure multi-tenant services.

Licensed under [AGPL-3.0](LICENSE).
