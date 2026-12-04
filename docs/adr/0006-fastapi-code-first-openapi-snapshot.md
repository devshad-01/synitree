# 0006 — FastAPI and Pydantic v2, code-first, with a committed OpenAPI snapshot

- Status: Accepted
- Date: 2026-12-04

## Context

The control-plane API needs routing, request validation, consistent errors and a published contract
that clients and generated SDKs can rely on. The risk with code-first frameworks is that the contract
changes silently as a side effect of refactoring a model.

## Decision

- Use **FastAPI** with **Pydantic v2** at the edge. Pydantic models live only in each context's
  `schemas.py` (and in config); domain objects stay plain dataclasses (ADR-0005).
- The OpenAPI document is generated from code (OpenAPI 3.1) and **committed at `api/openapi.json`**.
  `synitree openapi` prints it; `make openapi` regenerates it.
- A contract test (`tests/contract/test_openapi_snapshot.py`) fails when generated and committed
  differ. Changing the API therefore always shows up as a reviewed diff of the contract.
- All error responses are RFC 9457 problem details (`application/problem+json`), produced in one
  module (`platform.http.problems`), with a stable `code` and the `request_id`.
- Middleware is pure ASGI (request context and crash recovery, access log and metrics, body limit),
  never `BaseHTTPMiddleware`, which buffers bodies and breaks contextvars.
- **Routers declare their full prefix** (`APIRouter(prefix="/v1/tenants")`), and the app factory
  rejects any router whose prefix doesn't start with `/v1`. Since FastAPI 0.16x includes routers
  lazily, a prefix given at `include_router` time never reaches `scope["route"].path`, and metrics and
  logs need the whole route template to keep labels bounded.
- Versioning by URL prefix (`/v1`); breaking changes need a new prefix.

## Consequences

Positive:
- The most widely used modern Python API stack: async, typed, fast validation in pydantic-core.
- One source of truth (code), with the snapshot turning contract changes into explicit review items.
- Interactive docs for free at `/docs`.

Negative:
- Code-first means the contract is designed in Python types. Reviewers must read the snapshot diff, not
  just the code.
- FastAPI's internals change between releases (lazy router inclusion broke route templates once
  already). Pinned by the lock and covered by middleware tests.
- Pydantic at the edge plus dataclasses inside means explicit mapping code.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Spec-first YAML + datamodel-codegen | Generated models are awkward to extend; two artefacts to keep in step; less idiomatic in Python |
| Litestar | Strong design, but a smaller ecosystem and hiring pool |
| Django + DRF / Django Ninja | Brings an ORM and project structure that fight raw SQL and hexagonal layering |
| Flask + marshmallow | Sync-first; validation and docs need more assembly |
| gRPC | Less approachable for integration users who expect REST and JSON |
