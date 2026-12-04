# 04 — API

Status: Conventions, errors and probes (M0); tenants, API keys, authentication, connections and sync pairs (M1) implemented. Other resources land in M1–M5.

## Contract

The API is defined in code with FastAPI and Pydantic v2. The generated OpenAPI 3.1 document is committed as [`api/openapi.json`](../api/openapi.json), and `tests/contract/test_openapi_snapshot.py` fails whenever the code's contract and the committed file differ ([ADR-0006](adr/0006-fastapi-code-first-openapi-snapshot.md)). Regenerate with `make openapi`. Every contract change therefore shows up as a reviewable diff.

Interactive docs are served at `/docs` on the API listener.

## Listeners

| Listener | Default | Serves |
|---|---|---|
| API | `SYNITREE_HTTP_ADDR=127.0.0.1:8080` | `/v1/...`, `/docs`, `/openapi.json` |
| Admin | `SYNITREE_ADMIN_ADDR=127.0.0.1:9090` | `/livez`, `/readyz`, `/metrics` |

| Probe | Meaning | Checks dependencies? |
|---|---|---|
| `GET /livez` | The process is running | No. A database outage must not restart pods |
| `GET /readyz` | Ready for traffic: `{"status":"ready","checks":{"database":"ok"}}`, or 503 with `"failing"` | Yes, `SELECT 1` with a 2 s timeout |
| `GET /metrics` | Prometheus text format | n/a |

## Conventions

| Topic | Rule |
|---|---|
| Versioning | URL prefix `/v1`. Breaking changes mean `/v2`; additive changes don't |
| Router prefixes | Each context router declares its full prefix, e.g. `APIRouter(prefix="/v1/tenants")`. The app factory rejects routers that don't start with `/v1`. FastAPI includes routers lazily, so only a router's own prefix reaches the route template that metrics and logs are labelled by |
| Media type | `application/json`; errors `application/problem+json` |
| Naming | `snake_case` fields; plural resource nouns |
| IDs | UUID strings |
| Timestamps | RFC 3339 UTC, e.g. `2026-12-04T10:00:00Z` |
| Request id | `X-Request-ID` is accepted if it matches `[A-Za-z0-9._-]{1,128}`, otherwise generated; always echoed and included in logs and problem bodies |
| Body size | 1 MiB by default (`SYNITREE_MAX_BODY_BYTES`). Over-limit bodies get 413, whether declared by `Content-Length` or streamed |
| Pagination | Cursor-based: `?limit=50&cursor=<opaque>` → `{"items":[...],"next_cursor":"..."}`. Cursors are opaque base64 of the last row's `(created_at, id)`. They aren't signed: every query that uses one runs under RLS, so a forged cursor can only skip rows the caller can already see |
| Concurrency | Mutable resources expose `version` and return `ETag: "<version>"`; updates require `If-Match: "<version>"`, otherwise 428; a stale or malformed tag gets 412 |
| Idempotency | Planned: `POST` will accept `Idempotency-Key`; a repeat with the same key and body returns the stored response, a different body returns 409 |

## Authentication

```
Authorization: Bearer stk_<12 hex prefix>_<43-char secret>
```

- Keys carry 256 bits of randomness and are shown once, at creation. Only `SHA-256(key)` is stored; lookup is by prefix with a constant-time compare.
- A key belongs to exactly one tenant. The authenticated tenant id becomes the `TenantUnitOfWork` scope for the request, so RLS enforces isolation even if a handler forgets to filter. The id is also bound to every log line as `tenant_id`.
- Missing, malformed, unknown, wrong and revoked keys all return the same 401 (`detail: "invalid credentials"`, or `"missing credentials"` with no header) and a `WWW-Authenticate: Bearer realm="synitree"` challenge.
- **Tenants are created by an operator**, not by tenant keys: `POST /v1/tenants` takes `Authorization: Bearer $SYNITREE_OPERATOR_TOKEN` (at least 32 chars). It is disabled (403) when the token is unset. Provisioning writes the tenant and its first API key in one transaction and returns that key's token, so no tenant can exist without a way in.
- **Rate limits:** token buckets per API key (`SYNITREE_RATE_LIMIT_PER_KEY`, default `600/60`) and per tenant (`SYNITREE_RATE_LIMIT_PER_TENANT`, default `1200/60`). Every authenticated response carries the tighter policy in the IETF draft headers, e.g. `RateLimit-Policy: "key";q=600;w=60` and `RateLimit: "key";r=599;t=1`. Over the limit: `429` `rate_limited` with `Retry-After`. Buckets are per instance, so N replicas allow up to N × the quota; a shared limiter would cost a round trip per request.

## Connections

Credentials are **write-only**: accepted on create and update, encrypted before they reach the database, never returned. `base_url` must be `https` and every address its host resolves to must pass the egress policy ([ADR-0017](adr/0017-ssrf-safe-egress.md)). Plain `http` is accepted only for hosts inside the operator's `SYNITREE_EGRESS_ALLOWED_NETWORKS`. A `PATCH` with new `credentials` re-encrypts them under the active key.

```http
PATCH /v1/connections/0193…
Authorization: Bearer stk_…
If-Match: "1"

{"name": "gitea-prod", "credentials": {"token": "…"}}
```

```http
HTTP/1.1 200 OK
ETag: "2"
```

## Errors: RFC 9457 problem details

Every error, from any layer, leaves through `platform/http/problems.py`. Each operation lists the problems it can return in the OpenAPI document, typed as the `Problem` schema under `application/problem+json`:

```json
{
  "type": "about:blank",
  "title": "Not Found",
  "status": 404,
  "code": "not_found",
  "detail": "sync pair 6f0c… does not exist",
  "request_id": "64f6e4d6d5b444a8a02bb535d5f40cb9"
}
```

`type` is `about:blank`, so `title` is the HTTP status phrase. `code` is the stable, machine-readable member clients switch on. Validation failures add `errors: [{location, message, type}]`.

| Domain error (`synitree.shared.errors`) | Status | `code` |
|---|---|---|
| `ValidationFailedError` | 422 | `validation_failed` |
| `UnauthenticatedError` | 401 | `unauthenticated` |
| `ForbiddenError` | 403 | `forbidden` |
| `NotFoundError` | 404 | `not_found` |
| `ConflictError` | 409 | `conflict` |
| `RateLimitedError` | 429 | `rate_limited` |
| `UnavailableError` | 503 | `unavailable` |
| Request schema mismatch | 422 | `validation_failed` |
| Unknown route / wrong method | 404 / 405 | `not_found` / `method_not_allowed` |
| Body over limit | 413 | `body_too_large` |
| Anything unhandled | 500 | `internal`. Details are logged, never returned |

Domain code never imports FastAPI; services raise these errors and the edge translates them ([15-code-architecture.md](15-code-architecture.md)).

## Resources (planned)

| Method | Path | Purpose | Milestone |
|---|---|---|---|
| POST | `/v1/tenants` | Create tenant and its first key (operator credential) | M1, implemented |
| GET | `/v1/tenant` | The caller's tenant | M1, implemented |
| POST, GET | `/v1/api-keys` | Issue, list keys | M1, implemented |
| DELETE | `/v1/api-keys/{id}` | Revoke | M1, implemented |
| POST, GET | `/v1/connections` | Register, list | M1, implemented |
| GET, PATCH, DELETE | `/v1/connections/{id}` | Read, update, remove | M1, implemented |
| POST | `/v1/connections/{id}/test` | Check credentials and reachability | M2 (needs connectors) |
| POST, GET | `/v1/sync-pairs` | Create, list | M1, implemented |
| GET, PATCH, DELETE | `/v1/sync-pairs/{id}` | Read, update, remove | M1, implemented |
| POST | `/v1/sync-pairs/{id}:pause`, `:resume` | State changes; idempotent | M1, implemented |
| GET | `/v1/sync-pairs/{id}/deliveries` | Outbox rows and attempts | M3 |
| POST | `/v1/deliveries/{id}:replay` | Replay a dead delivery | M3 |
| POST | `/v1/sync-pairs/{id}/deliveries:replay` | Bulk replay with filters | M3 |
| POST | `/v1/webhooks/{connection_id}` | Signed inbound webhook | M4 |
| GET | `/v1/sync-pairs/{id}/conflicts` | Open conflicts | M4 |
| POST | `/v1/conflicts/{id}:resolve` | Choose side or supply merged fields | M4 |
| GET | `/v1/sync-pairs/{id}/drift` | Latest drift report | M5 |

Custom actions use the `:verb` suffix (Google AIP-136 style) instead of overloading `PATCH`. Routes declare the id as `{pair_id:uuid}` so the converter stops at the colon; a malformed id therefore gets 404 rather than 422.

A rejected mapping returns every issue at once, located by path:

```json
{
  "status": 422, "code": "validation_failed", "detail": "the mapping is invalid",
  "errors": [
    {"location": ["body", "mapping", "fields", 0, "transform"], "message": "'lower' isn't reversible; set a one-way direction", "type": "validation_failed"}
  ]
}
```

## Example: create a sync pair (M1)

```http
POST /v1/sync-pairs
Authorization: Bearer stk_ab12cd34_…
Idempotency-Key: 7d1c…
Content-Type: application/json

{
  "side_a": {"connection_id": "…", "entity": "issue"},
  "side_b": {"connection_id": "…", "entity": "user_story"},
  "direction": "both",
  "conflict_policy": "merge_then_manual",
  "delete_policy": "tombstone",
  "mapping": {"fields": [{"a": "title", "b": "subject"}]}
}
```

```http
HTTP/1.1 201 Created
Location: /v1/sync-pairs/3b9e…
ETag: "1"
```
