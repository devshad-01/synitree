# 0010 — At-least-once delivery with idempotent connector writes

- Status: Accepted
- Date: 2026-12-04

## Context

Over a network, exactly-once delivery is impossible. A destination can apply a write and the response
can still be lost to a timeout or a dropped connection. The sender can't tell "never arrived" from
"arrived but unacknowledged". Systems that claim exactly-once either define it narrowly or are wrong.

What users actually need is for the business outcome to happen once: one issue created, not two.

## Decision

- Synitree guarantees **at-least-once delivery**. A delivery is retried until it succeeds,
  permanently fails, or exhausts its retry budget and goes to the dead-letter state.
- Every planned write carries a **stable idempotency key**, derived from
  `(sync_pair_id, source_change_id, operation)`, so the same logical write always has the same key
  across retries, worker restarts and replays.
- Connectors must make writes **effectively-once** using, in order of preference:
  1. the destination's native idempotency-key header, if it has one;
  2. a natural key or external-id field (create-if-absent / upsert);
  3. lookup-before-create through the identity map, with the created id recorded atomically on success.
- Connectors classify failures through the SDK's error types: `RetryableError`, `PermanentError`,
  `RateLimitedError` (with retry-after), `AuthFailedError` (pauses the connection).
- The docs and README say "at-least-once delivery, effectively-once outcomes", and never
  "exactly-once".

## Consequences

Positive:
- Honest guarantees that hold under crashes, timeouts and replays.
- Replay from the dead-letter queue is safe by construction.
- The chaos harness (M3) can assert a clear property: no lost writes, no duplicated outcomes.

Negative:
- Every connector carries an idempotency obligation. The conformance suite tests it with injected
  "applied but response lost" faults.
- Some destinations offer none of the three mechanisms. Such connectors must document a
  duplicate-window risk, or not support creates.
- Lookups before creates cost extra API calls.

## Alternatives considered

| Alternative | Why not |
|---|---|
| At-most-once | Silently loses changes; unacceptable for sync |
| Claim exactly-once | False under network partitions; erodes trust when it fails |
| Two-phase commit with destinations | External APIs don't participate in distributed transactions |
| Deduplicate only on Synitree's side | Can't detect a write the destination applied whose response was lost |
