# 0009 — Postgres transactional outbox with `SKIP LOCKED` instead of a broker

- Status: Accepted
- Date: 2026-12-04

## Context

When the planner decides that a change on system A means a write to system B, two things must happen
atomically: record the decision (identity-map and change-log state) and enqueue the write. With a
separate broker that's a dual write: commit to Postgres, then publish. A crash in between either loses
the write or publishes something that was never committed.

Throughput targets are thousands of deliveries per second at most, not millions. One developer runs
the system.

## Decision

- Planned writes go into an **`outbox` table in the same transaction** as the state that caused them.
- Delivery workers **claim** rows with `SELECT … FOR UPDATE SKIP LOCKED`, in batches, ordered by
  `next_attempt_at`. Concurrent workers never block one another and never claim the same row.
- A claim takes a **lease** (`leased_until`, fencing token; ADR-0012). The row stays in the table
  through its whole lifecycle (`pending → in_flight → succeeded | retry_scheduled | dead`), so its
  history is queryable.
- Per-record ordering is kept by head-of-line claiming (ADR-0011).
- Delivery sits behind a port. If M6 benchmarks show Postgres is the bottleneck, a broker can be added
  behind it without changing the planner.
- Completed rows are pruned by a retention job; attempts are kept in a separate `delivery_attempts`
  table.

## Consequences

Positive:
- No dual-write problem: enqueue is atomic with the state change by construction.
- One system to run, back up and reason about. The queue is inspectable with SQL.
- Retries, scheduling and dead-lettering are ordinary columns and queries.

Negative:
- Postgres carries queue load: write amplification, vacuum pressure on a hot table. Mitigated by
  batching, partial indexes on pending rows, fillfactor tuning and retention.
- Polling adds latency (claim interval). `LISTEN/NOTIFY` can wake idle workers; not required for
  correctness.
- A ceiling exists. It's measured in M6 rather than guessed.

## Alternatives considered

| Alternative | Why not |
|---|---|
| RabbitMQ / Kafka + publish after commit | Dual write; needs its own outbox anyway to be correct |
| Celery / RQ / Dramatiq | Adds a broker, a second execution model and weaker visibility into per-record state |
| Debezium CDC from the outbox | Correct, but a heavy stack (Kafka Connect) for this scale |
| Redis streams | Another stateful system, with persistence trade-offs for money-like correctness |
| pgmq / pg-boss style extension | Viable; hand-rolled SQL gives control over head-of-line ordering and fencing |
