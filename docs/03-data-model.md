# 03 — Data model

Status: `tenants` implemented (M0); other tables designed, landing M1–M5.

## Conventions

- PostgreSQL 17. Primary keys are `uuid DEFAULT gen_random_uuid()`, except high-volume append tables, which use `bigint GENERATED ALWAYS AS IDENTITY` for index locality and ordering.
- Every tenant-owned table has `tenant_id uuid NOT NULL REFERENCES tenants(id)`, row-level security **enabled and forced**, and the standard policy below ([ADR-0008](adr/0008-rls-force-three-roles-tenant-uow.md)).
- Timestamps are `timestamptz`; the application never stores local time.
- Schema changes are Alembic revisions written as raw SQL, shipped inside the package and applied by `synitree migrate` as `synitree_owner` ([ADR-0007](adr/0007-psycopg-raw-sql-unit-of-work-alembic.md)).
- Enumerations are `text` with `CHECK` constraints, mirrored by `StrEnum` in the domain. They are cheaper to evolve than PostgreSQL enum types.

## Roles and privileges

| Role | Attributes | Used by | Grants |
|---|---|---|---|
| `synitree_owner` | LOGIN, owns database and schema | `migrate` | Everything; still subject to RLS because of `FORCE` |
| `synitree_app` | LOGIN, NOBYPASSRLS | `serve`, `worker` | DML on all tables via default privileges; RLS restricts rows |
| `synitree_system` | LOGIN, BYPASSRLS | API-key lookup, outbox claiming, poll scheduling | Only explicit table grants, deliberately few |

Roles are created outside migrations by `deploy/postgres/init/01-roles.sh` (superuser, once per cluster). `idle_in_transaction_session_timeout = 30s` is set on both runtime roles, so a stuck transaction can't hold row locks indefinitely.

## Tenant isolation policy

```sql
ALTER TABLE <t> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <t> FORCE ROW LEVEL SECURITY;  -- without FORCE the owner bypasses the policy

CREATE POLICY tenant_isolation ON <t>
    USING      (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
```

`current_setting(..., true)` returns NULL when the setting was never defined and `''` once it has been defined in the session; `NULLIF` turns both into NULL, and `tenant_id = NULL` matches nothing. **An unscoped session sees zero rows**; it never errors into a fallback. `TenantUnitOfWork` sets the value with `set_config('app.tenant_id', $1, true)`, so it is transaction-local and can't survive on a pooled connection. These three properties are covered by `tests/integration/test_tenant_isolation.py`.

## Entity relationships

```mermaid
erDiagram
    tenants ||--o{ api_keys : has
    tenants ||--o{ connections : has
    tenants ||--o{ sync_pairs : has
    connections ||--o{ sync_pairs : "side a / side b"
    sync_pairs ||--o{ poll_cursors : "per side"
    sync_pairs ||--o{ change_events : captures
    sync_pairs ||--o{ identity_map : links
    identity_map ||--o| base_snapshots : "last agreed state"
    change_events ||--o{ outbox : plans
    outbox ||--o{ delivery_attempts : records
    sync_pairs ||--o{ conflicts : raises
    sync_pairs ||--o{ drift_reports : reconciles
```

## Tables

### `tenants` (M0, implemented)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | The tenant id itself is the RLS key |
| name | text | 1–200 chars |
| created_at, updated_at | timestamptz | |

Policy compares `id` (not `tenant_id`). `synitree_system` has `SELECT, INSERT` for provisioning.

### `api_keys` (M1)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| tenant_id | uuid FK | |
| prefix | text UNIQUE | First 8 chars of the key, shown in listings and used for lookup |
| secret_hash | bytea | SHA-256 of the full key. Keys are 256-bit random, so a slow KDF adds nothing |
| name | text | |
| last_used_at | timestamptz | Updated at most once a minute |
| revoked_at | timestamptz NULL | |

Authentication runs before a tenant is known, so lookup by `prefix` uses `synitree_system`, which is granted `SELECT` on this table only. Comparison is constant-time.

### `connections` (M1)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| tenant_id | uuid FK | |
| connector | text | Entry-point name, e.g. `gitea` |
| base_url | text | Validated against the egress policy on save |
| config | jsonb | Non-secret settings, validated by the connector's schema |
| credentials | bytea | Envelope ciphertext ([ADR-0018](adr/0018-envelope-encryption-credentials.md)) |
| credentials_key_id | text | Key that wrapped the data key; enables rotation |

### `sync_pairs` (M1)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| tenant_id | uuid FK | |
| side_a, side_b | uuid FK connections | |
| entity_a, entity_b | text | e.g. `issue` ↔ `user_story` |
| direction | text | `a_to_b` \| `b_to_a` \| `both` |
| mapping | jsonb | [08-mapping-spec.md](08-mapping-spec.md); validated on write |
| conflict_policy | text | `merge_then_manual` \| `prefer_a` \| `prefer_b` \| `last_writer_wins` |
| delete_policy | text | `propagate` \| `ignore` \| `tombstone` |
| state | text | `active` \| `paused` |
| version | int | Optimistic concurrency for API updates (`If-Match`) |

### `poll_cursors` (M2)

`(sync_pair_id, side)` PK, `cursor jsonb` (the compound cursor, [05-sync-semantics.md](05-sync-semantics.md)), `next_poll_at timestamptz`, `lease_owner text`, `lease_expires_at timestamptz`.

### `change_events` (M2), append-only

| Column | Type | Notes |
|---|---|---|
| id | bigint identity PK | Capture order |
| tenant_id, sync_pair_id | uuid | |
| side | text | `a` \| `b` |
| external_id | text | Record id in the source system |
| external_version | text | Source's version or `updated_at` |
| kind | text | `upsert` \| `delete` |
| payload | jsonb | Source record as captured |
| payload_hash | bytea | SHA-256 of canonical JSON; detects no-op changes |
| origin | text | `poll` \| `webhook` \| `reconcile` |
| captured_at | timestamptz | |
| planned_at | timestamptz NULL | Set when the planner consumes it |

`UNIQUE (sync_pair_id, side, external_id, external_version)` makes overlapping polls and duplicate webhooks idempotent at ingest.

### `identity_map` (M2)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | Also the **sync key**: stable across both sides |
| tenant_id, sync_pair_id | uuid | |
| a_id, b_id | text NULL | `UNIQUE (sync_pair_id, a_id)`, `UNIQUE (sync_pair_id, b_id)` |
| a_version, b_version | text NULL | Last version Synitree wrote or saw |
| a_written_hash, b_written_hash | bytea NULL | Hash of what Synitree last wrote, for echo detection |
| deleted_at | timestamptz NULL | Tombstone |

### `base_snapshots` (M4)

`identity_id` PK/FK, `fields jsonb`: the last state both sides agreed on, in canonical (mapped) form. It is the common ancestor for three-way merge ([ADR-0014](adr/0014-three-way-merge-base-snapshots.md)).

### `outbox` (M2)

| Column | Type | Notes |
|---|---|---|
| id | bigint identity PK | Planning order |
| tenant_id, sync_pair_id | uuid | |
| identity_id | uuid | Ordering key: one in-flight row per record |
| target_side | text | |
| operation | text | `create` \| `update` \| `delete` |
| payload | jsonb | Mapped record for the destination |
| idempotency_key | text UNIQUE | `sha256(identity_id, change_event_id, operation)` |
| status | text | `pending` \| `in_flight` \| `succeeded` \| `dead` |
| attempts | int | |
| next_attempt_at | timestamptz | |
| lease_owner | text NULL | |
| lease_expires_at | timestamptz NULL | |
| fencing_token | bigint | Incremented on every claim ([ADR-0012](adr/0012-lease-fencing-tokens.md)) |
| last_error | jsonb NULL | Error class, message, retryable |
| trace_context | text NULL | W3C `traceparent`, so delivery joins the capture trace |

Indexes: partial `(next_attempt_at) WHERE status = 'pending'`; `(identity_id, id) WHERE status IN ('pending','in_flight')` for the head-of-line anti-join.

### `delivery_attempts` (M3)

`id bigint`, `outbox_id`, `attempt`, `started_at`, `finished_at`, `outcome` (`succeeded` \| `retryable` \| `permanent` \| `fenced`), `http_status`, `error`. Retained 30 days.

### `endpoint_health` (M3)

`(tenant_id, connection_id)` PK, `state` (`closed` \| `open` \| `half_open`), `failure_count`, `paused_until`. Backs the circuit breaker.

### `conflicts` (M4), `drift_reports` (M5)

`conflicts`: identity, both versions, base, the conflicting field list, status `open | resolved`, resolution, resolver. `drift_reports`: run id, pair, counts of missing/extra/divergent records, sampled examples, repairs planned.

## Retention

| Data | Kept |
|---|---|
| `change_events` after planning | 7 days |
| `outbox` rows `succeeded` | 7 days |
| `outbox` rows `dead` | Until replayed or discarded |
| `delivery_attempts` | 30 days |
| `drift_reports` | 90 days |

Retention runs in the worker in small batches (`DELETE … WHERE id IN (SELECT … LIMIT 1000)`) to avoid long locks. Monthly partitioning of `change_events` and `delivery_attempts` is deferred until M6 measurements call for it.
