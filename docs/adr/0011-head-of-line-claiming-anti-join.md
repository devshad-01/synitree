# 0011 — Head-of-line claiming via an anti-join

- Status: Accepted
- Date: 2026-12-04

## Context

Changes to one record must be applied to the destination in order. If "set status = closed" overtakes
"set status = in progress", the destination ends up wrong. Plain `SKIP LOCKED` claiming lets two
workers take two outbox rows for the same record, and whichever finishes last wins.

We still want parallelism across records, and a slow or failing record mustn't block everyone else.

## Decision

Each outbox row carries an **ordering key**, `(sync_pair_id, target_entity, target_record_key)`, and a
monotonically increasing `seq`. A worker may claim a row only if it is the **head** for its key: no
earlier row for the same key is still unfinished.

```sql
SELECT o.id
FROM outbox o
WHERE o.state IN ('pending', 'retry_scheduled')
  AND o.next_attempt_at <= now()
  AND NOT EXISTS (
        SELECT 1 FROM outbox e
        WHERE e.ordering_key = o.ordering_key
          AND e.seq < o.seq
          AND e.state NOT IN ('succeeded', 'dead', 'superseded'))
ORDER BY o.next_attempt_at
LIMIT $1
FOR UPDATE OF o SKIP LOCKED;
```

- A row waiting on its predecessor's retry waits too. Ordering beats latency for one record.
- Before delivering, consecutive pending updates for one key may be **coalesced** into the latest
  state (earlier ones marked `superseded`) when the operation is a full-state update.
- A dead predecessor unblocks its successors, and the dead-letter entry records that later changes
  went ahead without it.
- Indexed by `(ordering_key, seq)` with a partial index on unfinished states.

## Consequences

Positive:
- Per-record order is preserved across any number of workers, with no application-level locks.
- Unrelated records proceed in parallel; one bad record only blocks its own queue.
- The claim is one statement, easy to test under concurrency (M3 chaos runs assert it).

Negative:
- The anti-join costs more than a plain claim. Bounded by the partial index; measured in M6.
- One failing record delays its later changes until retries finish or it dead-letters. This is
  intentional and visible in metrics.
- Coalescing is only valid for full-state updates; deltas must not be coalesced.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Plain `SKIP LOCKED` | Breaks per-record order under concurrency |
| Advisory lock per key | Extra round trips and lock bookkeeping; still needs the order check |
| Partition keys onto fixed workers | Rebalancing on scale-out is complex; hot keys pin a worker |
| Single delivery worker | Correct but doesn't scale |
| Kafka-style partitions | Requires a broker; see ADR-0009 |
