# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Added — sync pairs

- `/v1/sync-pairs`: create, list, get, update with `If-Match`, delete, and idempotent `:pause` / `:resume`.
- Mapping validation in the shared kernel: collects every structural issue and returns them in the problem's `errors`, each with its location.
- Migration `0004`: `sync_pairs` with forced RLS and composite `(tenant_id, connection)` foreign keys, so a cross-tenant reference is impossible at the database level.
- Deleting a connection that a pair still uses returns 409; deleting a tenant cascades cleanly.
- Domain errors can now carry structured `issues`.

### Added — connections

- `/v1/connections`: create, list, get, update and delete, with `ETag` / `If-Match` concurrency (428 without, 412 when stale).
- Credentials are write-only and envelope-encrypted with AES-256-GCM. Each blob is bound to its tenant and connection, and new writes use the first key in the keyring.
- Egress policy: `base_url` is resolved and every address checked against the deny list (loopback, private, link-local and metadata, CGNAT, IPv4-mapped, 6to4, Teredo, and more). `SYNITREE_EGRESS_ALLOWED_NETWORKS` is the operator's exception list.
- Migration `0003`: `connections` with forced RLS and an exact per-tenant limit of 100.
- `serve` now needs `SYNITREE_ENCRYPTION_KEYS`.

### Added — tenants and API keys

- `POST /v1/tenants` (operator token) provisions a tenant and its first API key in one transaction.
- `GET /v1/tenant`, and `POST`/`GET /v1/api-keys` and `DELETE /v1/api-keys/{id}` with cursor pagination.
- Bearer authentication with `stk_` keys: SHA-256 at rest, constant-time compare, one 401 for every failure, `last_used_at` throttled to once a minute.
- Migration `0002`: `api_keys` with forced RLS; `synitree_system` gets `SELECT` and `UPDATE (last_used_at)` only.
- Every operation documents its RFC 9457 problem responses in the OpenAPI document.
- `SYNITREE_OPERATOR_TOKEN`; `serve` now also needs `SYNITREE_SYSTEM_DATABASE_URL`.

### Added — M0 foundation (2026-12-04)

- Python 3.14 project: uv workspace with the `synitree` application and the `synitree-sdk` package, src layout.
- `synitree` CLI with `serve`, `worker`, `migrate up|down|status`, `healthcheck` and `version`.
- Structured concurrency supervisor: shared stop event, SIGINT/SIGTERM handling, shutdown deadline.
- Environment configuration with validation, secret redaction and an ordered encryption keyring.
- structlog logging with request ids carried in contextvars.
- PostgreSQL pools per role, `TenantUnitOfWork` and `SystemUnitOfWork`.
- Alembic migrations shipped in the package; `0001` creates `tenants` with forced row-level security.
- FastAPI app factory: RFC 9457 problem responses, request ids, body limit, access log, route-template metrics.
- Admin listener with `/livez`, `/readyz` and `/metrics`.
- Committed OpenAPI snapshot with a contract test.
- Tests: unit, integration against PostgreSQL 17 via testcontainers (RLS isolation, migration round trip), and an end-to-end test of the real process including graceful shutdown.
- Tooling: ruff, mypy `--strict`, import-linter contracts, deptry, pip-audit, pre-commit, Makefile.
- Multi-stage non-root container image, compose stack, GitHub Actions CI.
- Design docs 00–16, ADRs 0001–0022, provenance log.
