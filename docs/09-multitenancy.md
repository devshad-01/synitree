# 09 — Multitenancy

Status: Implemented (M0) for isolation; quotas and fairness are Design — lands in M1 (rate limits) and M6 (fairness)

Synitree is multi-tenant from the first migration. A tenant is the isolation boundary: every record a customer creates (API keys, connections, sync pairs, change events, outbox entries) belongs to exactly one tenant and must never be visible to another.

## Guarantees

| ID | Guarantee | Enforced by |
|---|---|---|
| MT-1 | A query with no tenant in scope returns zero rows | RLS policy compares against `NULLIF(current_setting('app.tenant_id', true), '')::uuid` |
| MT-2 | A tenant reads and writes only its own rows | `USING` and `WITH CHECK` on every tenant table |
| MT-3 | The table owner can't silently bypass the policy | `FORCE ROW LEVEL SECURITY` on every tenant table |
| MT-4 | Tenant scope never outlives the transaction | `set_config('app.tenant_id', …, is_local => true)` |
| MT-5 | Application code can't open a tenant transaction without a tenant | `TenantUnitOfWork` rejects the nil UUID; there is no other path to the `app` pool for services |
| MT-6 | One tenant can't starve others of API or worker capacity | Per-key and per-tenant API rate limits (M1, implemented, per instance), weighted fair claiming (M6) |

MT-1 to MT-5 are proven by `tests/integration/test_tenant_isolation.py` against PostgreSQL 17 with the production role script.

## Three database roles

See [ADR-0008](adr/0008-rls-force-three-roles-tenant-uow.md). Roles are created by `deploy/postgres/init/01-roles.sh`, outside migrations, because creating roles needs superuser rights the application never holds.

| Role | Attributes | Used by | Can do |
|---|---|---|---|
| `synitree_owner` | Owns the schema | `synitree migrate` only | DDL; subject to RLS on its own tables because of `FORCE` |
| `synitree_app` | `NOBYPASSRLS` | `serve`, `worker` via `TenantUnitOfWork` | DML on tenant tables, filtered by RLS |
| `synitree_system` | `BYPASSRLS` | API-key lookup, outbox claiming | Only the few tables explicitly granted to it |

`synitree_system` bypasses RLS, which is safe only because its grants are narrow and reviewed per migration. Today it holds `SELECT, INSERT` on `tenants` and `SELECT, UPDATE (last_used_at)` on `api_keys`; M2 adds claim rights on the outbox.

Tenant provisioning doesn't need it. The service generates the tenant id first and opens a `TenantUnitOfWork` scoped to that id, so the `tenants` policy's `WITH CHECK` admits exactly the new row, and the tenant and its first API key commit together as `synitree_app`. A new grant to this role is a security review item ([10-threat-model.md](10-threat-model.md)).

Both runtime roles have `idle_in_transaction_session_timeout = 30s`, so a stuck transaction can't hold locks indefinitely.

## Request flow

```mermaid
sequenceDiagram
    participant C as API client
    participant A as serve (FastAPI)
    participant S as system pool
    participant P as app pool
    participant DB as PostgreSQL
    C->>A: request + API key
    A->>S: SystemUnitOfWork: look up key hash
    S->>DB: SELECT tenant_id FROM api_keys WHERE hash = …
    DB-->>A: tenant_id
    A->>P: TenantUnitOfWork(tenant_id)
    P->>DB: BEGIN; SELECT set_config('app.tenant_id', …, true)
    P->>DB: tenant queries (RLS applies)
    P->>DB: COMMIT (setting discarded)
    A-->>C: response
```

The tenant id comes only from the authenticated credential, never from a path or body parameter. A path containing another tenant's resource id simply finds nothing and returns 404, which also avoids confirming that the resource exists.

## Writing a tenant table

Every new tenant-owned table follows the same checklist, reviewed in the migration PR:

1. `tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE`, leading every index that serves tenant queries.
2. `ENABLE` and `FORCE ROW LEVEL SECURITY`.
3. Policy `tenant_isolation` with both `USING` and `WITH CHECK` on `tenant_id`.
4. No grant to `synitree_system` unless a cross-tenant operation needs it, with the reason in a SQL comment.
5. An integration test proving the unset-scope and cross-tenant cases.

## Quotas and fairness

- **API (M1, implemented):** token-bucket rate limits per API key and per tenant, returned as `429` problems with `Retry-After` and IETF `RateLimit` headers. Buckets live in each instance's memory (LRU-bounded at 100,000 keys), so limits scale with replica count; that's documented rather than hidden.
- **Workers (M6):** outbox claiming picks tenants in weighted round-robin before picking rows, so a tenant with a million pending changes doesn't delay a tenant with ten. Fairness is measured in [benchmarks.md](benchmarks.md).
- **Hard limits (M1):** maximum connections and sync pairs per tenant, enforced in the service layer with `ConflictError`.
