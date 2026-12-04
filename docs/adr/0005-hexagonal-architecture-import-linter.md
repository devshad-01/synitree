# 0005 — Hexagonal architecture per bounded context, enforced by import-linter

- Status: Accepted
- Date: 2026-12-04

## Context

The interesting logic in Synitree (planning, merging, retry policy, conflict rules) has to be testable
without a database or an HTTP server, and must not be shaped by the framework of the day. Python has
no `internal` visibility, so nothing stops a FastAPI router from importing a repository directly, or a
domain module from importing psycopg.

## Decision

Organise code as a **modular monolith of bounded contexts** (`controlplane.tenants`,
`dataplane.delivery`, …), each built as **ports and adapters**:

| Module | Contains | May import |
|---|---|---|
| `domain.py` | Entities, value objects, invariants (frozen dataclasses) | stdlib, `synitree.shared` |
| `ports.py` | `typing.Protocol` interfaces the service needs | `domain` |
| `service.py` | Use cases (application layer) | `domain`, `ports` |
| `repository.py` | psycopg adapter implementing a port | `domain`, `platform.db` |
| `schemas.py` | Pydantic request/response DTOs | `domain` |
| `api.py` | Thin FastAPI router | `service`, `schemas` |

- **Ports are declared by the consumer** (the service), not by the adapter. Adapters satisfy them
  structurally, so tests pass simple fakes with no inheritance.
- Domain code raises `synitree.shared.errors` exceptions; only the HTTP edge maps them to RFC 9457.
- Wiring happens only in `synitree.bootstrap` (constructor injection; no DI framework).

**import-linter** contracts run in CI and pre-commit. Today:
1. Top-level layers: `cli` → `bootstrap` → (`controlplane` | `dataplane` | `connectors`, mutually
   independent) → `platform` → `shared`.
2. `synitree_sdk` imports nothing from `synitree`.
3. `synitree.shared` imports no third-party framework (FastAPI, Pydantic, psycopg, httpx, structlog…).

From M1, as contexts gain code, per-context layer contracts (`api` → `service` → `ports` → `domain`)
and a forbidden contract keeping `domain` free of `platform` are added in the same change.

## Consequences

Positive:
- Domain and service code is unit-tested with in-memory fakes in milliseconds.
- Swapping an adapter (another driver, a broker behind the outbox port) doesn't touch use cases.
- Boundaries are checked by a tool, not by memory or goodwill.

Negative:
- More files per feature than a "routes call the database" style. Kept proportionate: a context only
  gets the modules it needs.
- Mapping between DTOs, domain objects and rows is boilerplate. Accepted for the isolation it buys.
- Contracts must be updated as contexts appear, or they protect nothing.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Layered by technical type (`routers/`, `models/`, `services/`) | Features scatter across folders; contexts leak into each other |
| Active Record / ORM models as domain | Domain becomes persistence-shaped and DB-bound in tests |
| DI container (dependency-injector, lagom) | Indirection without much benefit; a composition root is explicit and greppable |
| Convention only, no import-linter | Python won't enforce it; violations creep in unnoticed |
