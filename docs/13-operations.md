# 13 — Operations

Status: Implemented (M0) for deployment, configuration, probes and migrations; runbooks for the data plane apply from M2–M3

## Deployment shape

One container image, three roles ([ADR-0002](adr/0002-modular-monolith-cli-roles.md)).

```mermaid
flowchart LR
    migrate["synitree migrate up<br/>(one-shot, owner role)"] --> pg[(PostgreSQL 17)]
    serve["synitree serve × N<br/>API :8080 · admin :9090"] --> pg
    worker["synitree worker × M<br/>admin :9090"] --> pg
```

- The image runs as a non-root user with `ENTRYPOINT ["synitree"]`; the default command is `serve`.
- `migrate` runs to completion before `serve` and `worker` start (compose: `service_completed_successfully`).
- `serve` is stateless and scales horizontally behind a load balancer. `worker` scales horizontally; workers coordinate only through row locks and leases in PostgreSQL.
- `deploy/compose.yaml` is the reference deployment. It publishes ports on `127.0.0.1` only.

```bash
make up                                                        # PostgreSQL only
docker compose -f deploy/compose.yaml --profile app up --build # full stack
```

## Configuration

All configuration comes from environment variables ([ADR-0020](adr/0020-env-config-pydantic-settings.md)). Invalid values stop the process with exit code 2 and a message naming the variable. Each role checks only what it needs.

| Variable | Default | Needed by | Notes |
|---|---|---|---|
| `SYNITREE_DATABASE_URL` | — | serve, worker | `synitree_app` role |
| `SYNITREE_SYSTEM_DATABASE_URL` | — | serve, worker | `synitree_system` role (API-key lookup, outbox claiming) |
| `SYNITREE_EGRESS_ALLOWED_NETWORKS` | unset | serve, worker | Comma-separated CIDRs exempt from the egress deny list, for self-hosted systems on private networks. Operator-only |
| `SYNITREE_RATE_LIMIT_PER_KEY` | `600/60` | serve | `<requests>/<seconds>` token bucket per API key; empty disables. Per instance |
| `SYNITREE_RATE_LIMIT_PER_TENANT` | `1200/60` | serve | The same, shared by all of a tenant's keys |
| `SYNITREE_OPERATOR_TOKEN` | unset | serve | Bearer token for `POST /v1/tenants`, at least 32 chars. Unset disables tenant creation |
| `SYNITREE_MIGRATE_DATABASE_URL` | — | migrate | `synitree_owner` role |
| `SYNITREE_HTTP_ADDR` | `127.0.0.1:8080` | serve | Use `0.0.0.0:8080` inside containers |
| `SYNITREE_ADMIN_ADDR` | `127.0.0.1:9090` | serve, worker | Probes and `/metrics`; never expose publicly |
| `SYNITREE_LOG_LEVEL` | `info` | all | `debug`, `info`, `warning`, `error` |
| `SYNITREE_LOG_FORMAT` | `json` | all | `json` or `console` |
| `SYNITREE_SHUTDOWN_TIMEOUT` | `15` | serve, worker | Seconds to drain after SIGTERM before cancelling |
| `SYNITREE_MAX_BODY_BYTES` | `1048576` | serve | Larger bodies get `413` |
| `SYNITREE_DB_POOL_MAX_SIZE` | `10` | serve, worker | Per pool, per process |
| `SYNITREE_ENCRYPTION_KEYS` | — | serve, worker (from M1) | `id:base64,id:base64`; each key 32 bytes; the **first** encrypts, all decrypt |
| `SYNITREE_BUILD_COMMIT` | `dev` | all | Set at image build; shown by `synitree version` |

Connection-pool sizing: total connections ≈ `(serve + worker processes) × pools × SYNITREE_DB_POOL_MAX_SIZE`. Keep it below PostgreSQL's `max_connections`, or put PgBouncer in transaction mode in front (the unit-of-work design is compatible because `app.tenant_id` is transaction-local).

## Probes

| Probe | Endpoint | Use as |
|---|---|---|
| Liveness | `GET :9090/livez` | Restart only if this fails |
| Readiness | `GET :9090/readyz` | Remove from load balancing while this fails |
| Container health | `synitree healthcheck` | Exit 0 when ready |

## Shutdown

On SIGTERM or SIGINT the supervisor sets one shared stop event. HTTP servers stop accepting connections and finish in-flight requests; workers finish or release their current claim. Anything still running after `SYNITREE_SHUTDOWN_TIMEOUT` is cancelled and the process exits non-zero. Orchestrator grace periods should exceed that timeout.

## Migrations

```bash
synitree migrate up            # to head
synitree migrate status        # exit 1 if not at head; useful in deploy gates
synitree migrate down [rev]    # one step by default
```

Migrations ship inside the package, so the image needs no source checkout. Each revision runs in its own transaction. Rules for zero-downtime changes: add before you use, backfill in batches, drop only after no running version reads the column, and never rename in place.

## Backups

- Continuous archiving (WAL) plus daily base backups; point-in-time recovery tested quarterly.
- Credentials are encrypted with keys that are **not** in the database. A backup is useless without `SYNITREE_ENCRYPTION_KEYS`, and the keys are useless without the backup. Store them separately.

## Runbooks

### Database unavailable
**Symptom:** `/readyz` returns 503 with `"database": "failing"`; `/livez` stays 200.
1. Confirm from the host: `pg_isready -h <host> -U synitree_app`.
2. Check connection counts against `max_connections`; pool exhaustion looks like an outage.
3. No restart is needed. Pools reconnect, and readiness recovers on its own.

### Migration failed
**Symptom:** the `migrate` job exits 1; `serve` and `worker` don't start.
1. Read the job log for the SQL error. The failed revision rolled back as a whole.
2. `synitree migrate status` shows the last applied revision.
3. **Tables exist but there is no `alembic_version`** (for example, a database created by a previous schema tool, or by hand): the error is `DuplicateTable`. For a development database, recreate it (`make reset`). For real data, compare the schema with the revision's SQL; if they match, run `alembic stamp` with the owner DSN, otherwise migrate the data explicitly. Never stamp blindly.

### Outbox stuck (from M2)
**Symptom:** `synitree_outbox_oldest_pending_age_seconds` keeps rising.
1. Check worker readiness and logs for claim errors.
2. Look for an open circuit breaker (`synitree_breaker_open`); a paused destination holds its rows on purpose until `paused_until`.
3. Look for a head-of-line blocker: a row retrying repeatedly blocks later changes to the same record by design ([ADR-0011](adr/0011-head-of-line-claiming-anti-join.md)). Inspect it with the deliveries API and move it to the DLQ if it is permanently failing.

### DLQ growing (from M3)
1. Group DLQ entries by connector and error code to find the common cause.
2. Fix the cause (credentials, mapping, destination schema).
3. Replay through the API; replays keep their idempotency keys, so a replay can't duplicate a record that did arrive.

### Rotate encryption keys
1. Generate a key: `python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"`.
2. Prepend it: `SYNITREE_ENCRYPTION_KEYS=k2:<new>,k1:<old>` and roll out every serve and worker process.
3. Run the re-wrap job (M1) and wait until it reports zero rows on `k1`.
4. Remove `k1` and roll out again.
