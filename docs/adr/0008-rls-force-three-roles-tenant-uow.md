# 0008 — Row-level security with FORCE, three database roles and `TenantUnitOfWork`

- Status: Accepted
- Date: 2026-12-04

## Context

Tenants share one database. A single missing `WHERE tenant_id = …` in any query would leak one
customer's data to another. Application-level filtering alone relies on every query being right
forever. Isolation must fail closed: a bug should produce zero rows, never someone else's rows.

Some work is legitimately cross-tenant: looking up an API key before the tenant is known, and claiming
outbox rows across tenants.

## Decision

**Three roles**, created outside migrations by `deploy/postgres/init/01-roles.sh`:

| Role | Attributes | Used by |
|---|---|---|
| `synitree_owner` | Owns the schema | `synitree migrate` only |
| `synitree_app` | `NOBYPASSRLS` | All tenant-scoped work |
| `synitree_system` | `BYPASSRLS`, granted only a few specific tables | API-key lookup, outbox claiming |

**Every tenant-scoped table** has `ENABLE` and **`FORCE ROW LEVEL SECURITY`** (without FORCE, the table
owner silently bypasses policies) and a policy of this shape:

```sql
USING      (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
```

`NULLIF` matters: once touched in a session, an unset setting reads back as `''`, and casting that
would error. With `NULLIF` it becomes `NULL` and matches nothing.

**`TenantUnitOfWork`** is the only way to run tenant-scoped SQL:
- it takes a `TenantId` and rejects the nil UUID;
- it opens a transaction and runs `set_config('app.tenant_id', $1, true)`. The `true` makes the setting
  transaction-local, so it dies at commit or rollback and a pooled connection can never carry one
  tenant's scope into another's work.

`SystemUnitOfWork` uses the system pool and is reserved for the narrow operations granted to that
role. Both roles get `idle_in_transaction_session_timeout = 30s`.

## Consequences

Positive:
- Fails closed: an unscoped `synitree_app` connection sees zero rows (proved by an integration test).
- Writes into another tenant are rejected by `WITH CHECK`, not just hidden.
- Defence in depth: application filtering stays, and RLS backs it.

Negative:
- RLS adds per-row predicate cost. Indexes lead with `tenant_id`; measured in M6.
- Cross-tenant operations need careful, explicitly reviewed grants to `synitree_system`.
- Debugging as the app role needs the setting applied, which can surprise newcomers. Documented in
  `docs/09-multitenancy.md`.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Application filtering only | One forgotten predicate leaks data; fails open |
| Schema per tenant | Migrations multiply; connection and catalogue bloat at hundreds of tenants |
| Database per tenant | Strongest isolation, highest operational cost; overkill here |
| Session-level `SET app.tenant_id` | Survives the transaction and leaks across pooled connections |
| One role with BYPASSRLS for workers | Turns every worker bug into a potential cross-tenant write |
