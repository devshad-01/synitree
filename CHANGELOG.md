# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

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
