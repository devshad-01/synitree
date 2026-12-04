# 06 — Delivery engine

Status: Design — basic delivery lands in M2; head-of-line claiming, leases, fencing, retries, breaker, DLQ and chaos proof in M3.

The delivery engine turns planned writes into calls to destination systems. Its job is to be **boring under failure**: crashes, timeouts, slow endpoints and duplicate workers must not lose, duplicate or reorder writes to the same record.

## Guarantees

| Guarantee | Mechanism |
|---|---|
| No lost write | Transactional outbox: the plan and its outbox row commit together ([ADR-0009](adr/0009-postgres-outbox-and-skip-locked.md)) |
| No duplicate effect | At-least-once delivery + an idempotency key on every write ([ADR-0010](adr/0010-at-least-once-idempotent-connectors.md)) |
| Per-record order | Head-of-line claiming: only the oldest unfinished row per identity is claimable ([ADR-0011](adr/0011-head-of-line-claiming-anti-join.md)) |
| No zombie commits | Leases with fencing tokens; completion is conditional on the token ([ADR-0012](adr/0012-lease-fencing-tokens.md)) |
| Bounded harm from a bad endpoint | Per-endpoint circuit breaker with `paused_until` |
| Visible permanent failures | Dead-letter status + replay API |

**Effectively-once, not exactly-once.** A destination can apply a write and the response can be lost. Synitree will then retry, and the idempotency key makes the retry harmless. That is the strongest honest guarantee across a network.

## Outbox lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: planner commits
    pending --> in_flight: claimed (lease + token)
    in_flight --> succeeded: completed with current token
    in_flight --> pending: retryable error (backoff)
    in_flight --> pending: lease expired (reclaimed)
    in_flight --> dead: permanent error or max attempts
    dead --> pending: replay
    succeeded --> [*]
```

The states are a `StrEnum` in `dataplane/outbox/domain.py`, and transitions are methods that refuse illegal moves. The SQL only persists transitions the domain allowed.

## Claiming: SKIP LOCKED + head-of-line anti-join

Workers claim in batches with a single statement as `synitree_system` (claiming spans tenants; everything after the claim runs in a `TenantUnitOfWork`):

```sql
WITH candidates AS (
    SELECT o.id
    FROM outbox o
    WHERE o.status = 'pending'
      AND o.next_attempt_at <= now()
      -- head of line: no older unfinished row for the same record
      AND NOT EXISTS (
          SELECT 1 FROM outbox older
          WHERE older.identity_id = o.identity_id
            AND older.id < o.id
            AND older.status IN ('pending', 'in_flight')
      )
      -- breaker: skip endpoints that are paused
      AND NOT EXISTS (
          SELECT 1 FROM endpoint_health h
          WHERE h.connection_id = o.target_connection_id
            AND h.paused_until > now()
      )
    ORDER BY o.next_attempt_at, o.id
    LIMIT %(batch)s
    FOR UPDATE OF o SKIP LOCKED
)
UPDATE outbox o
SET status           = 'in_flight',
    lease_owner      = %(worker_id)s,
    lease_expires_at = now() + %(lease)s,
    fencing_token    = o.fencing_token + 1,
    attempts         = o.attempts + 1
FROM candidates c
WHERE o.id = c.id
RETURNING o.id, o.tenant_id, o.fencing_token, o.payload, o.idempotency_key, o.trace_context;
```

- `SKIP LOCKED` lets N workers claim disjoint rows without a coordinator.
- The anti-join keeps a record's second write waiting until the first finishes, even if the first is in backoff. A per-record order violation would otherwise be possible whenever an older row is retrying.
- The partial index `(identity_id, id) WHERE status IN ('pending','in_flight')` keeps the anti-join an index probe.

## Leases and fencing tokens

A worker can stall (GC pause, network partition, suspended VM) past its lease. Another worker reclaims the row and delivers it. If the first worker wakes up and records *its* result, it overwrites newer state. That is a zombie commit.

Each claim increments `fencing_token`, and completion is conditional:

```sql
UPDATE outbox
SET status = 'succeeded', lease_owner = NULL, lease_expires_at = NULL
WHERE id = %(id)s AND fencing_token = %(token)s AND status = 'in_flight';
```

Zero rows updated means the lease was lost: the worker discards its result and records the attempt as `fenced`. The identity-map update happens in the same transaction and under the same predicate, so a fenced worker changes nothing ([ADR-0012](adr/0012-lease-fencing-tokens.md)). Destinations still see a possible duplicate call, which the idempotency key absorbs.

A reaper returns expired leases to `pending`:

```sql
UPDATE outbox SET status = 'pending', lease_owner = NULL
WHERE status = 'in_flight' AND lease_expires_at < now();
```

Long deliveries renew their lease at one third of its duration. If a renewal finds the token changed, the worker cancels the in-flight call.

## Retries

| Error class (from the SDK) | Action |
|---|---|
| `RetryableError` (timeouts, 5xx, connection errors) | Back off and retry |
| `RateLimitedError` with `retry_after` | Retry no earlier than `retry_after`; counts towards the breaker less heavily |
| `AuthError` | Pause the connection, alert; don't burn attempts |
| `PermanentError` (validation, 4xx other than 408/409/429) | Dead-letter immediately |
| `ConflictError` from the destination (version mismatch) | Re-plan from fresh state rather than blindly retrying |
| Unknown exception | Treat as retryable. An unclassified error is never dropped |

Backoff is exponential with **full jitter** (Brooks, AWS Architecture Blog), computed from the injected `Clock`:

```python
def next_delay(attempt: int, base: float = 1.0, cap: float = 900.0, rng: Random = ...) -> float:
    return rng.uniform(0, min(cap, base * 2**attempt))
```

Full jitter spreads retries from many workers so a recovering endpoint isn't hit by a synchronised wave. After `max_attempts` (default 12, roughly 3 hours of spread), the row goes to `dead`.

## Circuit breaker

Per `(tenant, connection)`, persisted in `endpoint_health` so every worker sees the same state:

```mermaid
stateDiagram-v2
    closed --> open: failure ratio > 50% over ≥ 20 calls in 60 s
    open --> half_open: paused_until reached
    half_open --> closed: probe succeeds
    half_open --> open: probe fails (pause doubles, capped)
```

While open, claiming skips that endpoint (`paused_until` in the claim query), so its rows stay `pending` without consuming attempts and other tenants' work flows freely.

## Dead letters and replay

`dead` rows keep the payload, the last error and the attempt history. Replay resets `status = 'pending'`, `attempts = 0` and `next_attempt_at = now()`, and keeps the idempotency key, so a write that did succeed after all isn't duplicated. Bulk replay filters by pair, error class and time range, and runs in batches.

## Worker structure (asyncio)

```mermaid
flowchart LR
    claimer[claimer task<br/>polls every 250 ms<br/>or on NOTIFY] -->|bounded asyncio.Queue| pool
    subgraph pool[delivery tasks · Semaphore N]
        d1[deliver] & d2[deliver] & d3[deliver]
    end
    pool --> completer[complete / fail<br/>conditional on token]
    reaper[lease reaper] --> db[(outbox)]
    claimer --> db
    completer --> db
```

- Everything runs under the role's `TaskGroup`; `stop` makes the claimer stop claiming, the queue drain and in-flight deliveries finish within the shutdown deadline. Anything unfinished keeps its lease and is reclaimed after expiry. That is safe by construction.
- Claimed work is bounded (`queue maxsize = batch × 2`), so a slow endpoint applies backpressure instead of growing memory.
- `LISTEN outbox_ready` + `pg_notify` from the planner cut idle latency; polling remains the fallback, because notifications are not durable.
- Every external call runs inside `asyncio.timeout(...)`.

## Fairness (M6)

A tenant with 1M pending rows must not starve the others. The claim query will select per tenant in round-robin (a `LATERAL` join over active tenants with a per-tenant limit), plus per-tenant concurrency caps. Measured against NFR-32 in [01-requirements.md](01-requirements.md).

## Proof: the chaos harness (M3)

`tests/chaos` drives the real engine against the `fake` connector with injected faults: random timeouts, 5xx, rate limits, "apply then drop the response", worker kills mid-delivery, lease expiry via `FakeClock`, and duplicate workers. Hypothesis generates the schedules. After each of 1,000 runs it asserts:

1. every planned write was applied or dead-lettered (no loss),
2. the fake destination holds each record exactly once (no duplicate effect),
3. per-record application order matches planning order,
4. no fenced worker changed state,
5. the system converges.
