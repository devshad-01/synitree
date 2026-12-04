# 00 — Vision

Status: Accepted

## Problem

Teams run work across several systems that each hold part of the truth: an issue tracker, a project board, a CRM, a support desk. Keeping records consistent between them is usually done with one-off scripts or webhook glue that:

- lose changes when a webhook is dropped or a destination is down,
- create duplicates when a request times out after the destination already applied it,
- ping-pong when both sides sync to each other,
- silently overwrite concurrent edits,
- leak data between customers when run as a shared service.

## What Synitree is

A **generic, multi-tenant, bidirectional record-sync engine**. An integration engineer connects two systems, says which entity flows between them and how fields map, and Synitree keeps the two sides converged, with guarantees it can state and prove:

- **No lost changes.** Every captured change reaches the other side or lands in a dead-letter queue a human can replay.
- **No duplicates.** At-least-once delivery combined with idempotent connector writes gives effectively-once outcomes ([ADR-0010](adr/0010-at-least-once-idempotent-connectors.md)). Synitree never claims exactly-once network delivery.
- **No ping-pong.** Synitree recognises its own writes when they echo back ([ADR-0015](adr/0015-layered-loop-prevention.md)).
- **No silent overwrites.** Concurrent edits are merged field by field against a base snapshot; true conflicts are surfaced, not guessed ([ADR-0014](adr/0014-three-way-merge-base-snapshots.md)).
- **Hard tenant isolation.** Enforced by PostgreSQL row-level security, failing closed ([ADR-0008](adr/0008-rls-force-three-roles-tenant-uow.md)).
- **Drift is found and repaired.** A reconciler compares both sides periodically, because webhooks and polls will eventually miss something.

## Who it is for

| Persona | Needs |
|---|---|
| Integration engineer | Configure connections and sync pairs over a REST API; inspect deliveries, conflicts and drift |
| Operator | Deploy with one image, scale workers independently, see queue health and SLOs |
| Connector author | Implement a small, typed contract and prove it with a conformance suite |

## Non-goals

- A visual workflow builder or arbitrary ETL. Synitree syncs records of an entity between two systems; it is not a general integration platform.
- Exactly-once delivery across the network. It is impossible in general; we promise effectively-once outcomes instead.
- Real-time streaming at millisecond latency. Seconds are the target.
- Domain-specific business logic for any vendor. Connectors adapt protocols; the core stays generic.
- A message broker. PostgreSQL is the queue until measurements say otherwise ([ADR-0009](adr/0009-postgres-outbox-and-skip-locked.md)).

## Success measures

| Measure | Target | How it is proven |
|---|---|---|
| Lost or duplicated changes under faults | 0 in 1,000 randomized chaos runs | Chaos harness (M3) |
| Cross-tenant reads | 0; unscoped sessions see 0 rows | RLS integration tests (M0) |
| Change-to-delivery latency, healthy path | p95 < 5 s | Load tests (M6) |
| Drift repaired after a missed webhook | Within one reconcile interval | Reconciliation test (M5) |
| Time for a new user to run the demo | < 5 minutes | M7 |

## Principles

1. **Honest guarantees over impressive ones.**
2. **PostgreSQL is the source of truth and the queue.** One transaction covers a state change and the work it causes.
3. **Fail closed.** No tenant set means no rows; a worker that lost its lease changes nothing; an unknown error is retried, never dropped.
4. **Pure domain, thin edges.** Business rules live in framework-free Python; HTTP, SQL and connectors are adapters ([ADR-0005](adr/0005-hexagonal-architecture-import-linter.md)).
5. **Exit criteria are tests or measurements**, never "the feature exists".
