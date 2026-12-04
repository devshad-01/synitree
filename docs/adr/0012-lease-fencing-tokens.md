# 0012 — Lease expiry with fencing tokens

- Status: Accepted
- Date: 2026-12-04

## Context

A worker that claims an outbox row can die, hang in a GC pause, or lose its network partway through.
The row must eventually be retried by someone else, so claims expire. But a "dead" worker can come
back to life after its lease has expired and another worker has taken the row. If the zombie then
records its result, it can overwrite the newer attempt's outcome, or mark as succeeded a write the
current owner is about to redo.

## Decision

- A claim sets `leased_until = now() + lease_duration` and increments **`fence`**, a per-row integer
  that only ever grows. The worker keeps the fence value it was given.
- Expired leases (`leased_until < now()`) are claimable again; reclaiming increments the fence again.
- **Every state transition after the claim is conditional on the fence**:

```sql
UPDATE outbox
SET state = 'succeeded', finished_at = now()
WHERE id = $1 AND fence = $2;
```

  Zero rows updated means the lease was lost. The worker discards its result and logs a
  `lease_lost` event. It must not retry, record or change anything else.
- Long deliveries extend their lease (heartbeat) with the same fence condition. A failed extension
  means stop.
- When a connector supports it, the fence goes into the destination request as part of the
  idempotency material, so the destination can reject stale writers too.
- Lease duration is configuration; heartbeats run at a third of it.

## Consequences

Positive:
- Zombie workers can't corrupt state: their commits affect zero rows.
- Crashed workers' work is picked up automatically after the lease expires.
- The M3 chaos harness checks the property directly ("no zombie commits").

Negative:
- A paused worker's external write may still land at the destination after it lost the lease. That is
  covered by idempotency (ADR-0010), not by fencing; fencing protects Synitree's own state.
- Lease duration trades fast takeover against false expiry for slow destinations.
- Every transition carries the extra predicate; easy to forget, so it lives only in the repository.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Hold the row lock for the whole delivery | Long transactions across network calls; connection exhaustion; vacuum blockage |
| Leases without fencing | Zombies overwrite newer outcomes |
| Timestamps as fences | Clock skew between workers makes ordering unreliable; an integer is unambiguous |
| External lock service (etcd, ZooKeeper) | Another system, for something one column and one predicate can do |
