# Architecture decision records

Format: MADR ([template](0000-template.md)). Accepted decisions are immutable; a change of mind is a
new ADR that supersedes the old one (ADR-0001).

| # | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-modular-monolith-cli-roles.md) | Modular monolith, one package, CLI roles | Accepted |
| [0003](0003-python-asyncio-structured-concurrency.md) | Python 3.14 with asyncio structured concurrency | Accepted |
| [0004](0004-uv-workspace-and-sdk-package.md) | uv workspace, src layout and a separate SDK package | Accepted |
| [0005](0005-hexagonal-architecture-import-linter.md) | Hexagonal architecture per bounded context, enforced by import-linter | Accepted |
| [0006](0006-fastapi-code-first-openapi-snapshot.md) | FastAPI and Pydantic v2, code-first, with a committed OpenAPI snapshot | Accepted |
| [0007](0007-psycopg-raw-sql-unit-of-work-alembic.md) | psycopg 3 with raw-SQL repositories, a Unit of Work and Alembic | Accepted |
| [0008](0008-rls-force-three-roles-tenant-uow.md) | Row-level security with FORCE, three roles and `TenantUnitOfWork` | Accepted |
| [0009](0009-postgres-outbox-and-skip-locked.md) | Postgres transactional outbox with `SKIP LOCKED` instead of a broker | Accepted |
| [0010](0010-at-least-once-idempotent-connectors.md) | At-least-once delivery with idempotent connector writes | Accepted |
| [0011](0011-head-of-line-claiming-anti-join.md) | Head-of-line claiming via an anti-join | Accepted |
| [0012](0012-lease-fencing-tokens.md) | Lease expiry with fencing tokens | Accepted |
| [0013](0013-in-process-sdk-entry-points.md) | In-process connector SDK, discovered through entry points | Accepted |
| [0014](0014-three-way-merge-base-snapshots.md) | Three-way merge on stored base snapshots | Accepted |
| [0015](0015-layered-loop-prevention.md) | Layered loop prevention | Accepted |
| [0016](0016-compound-overlapping-poll-cursor.md) | Compound, overlapping poll cursor | Accepted |
| [0017](0017-ssrf-safe-egress.md) | SSRF-safe egress | Accepted |
| [0018](0018-envelope-encryption-credentials.md) | Envelope encryption for connection credentials | Accepted |
| [0019](0019-structlog-otel-prometheus.md) | structlog, Prometheus and OpenTelemetry | Accepted |
| [0020](0020-env-config-pydantic-settings.md) | Environment-only configuration with pydantic-settings | Accepted |
| [0021](0021-testing-pytest-hypothesis-testcontainers.md) | Testing with pytest, hypothesis, testcontainers and an injected clock | Accepted |
| [0022](0022-agpl-3-0-license.md) | AGPL-3.0 licence | Accepted |
