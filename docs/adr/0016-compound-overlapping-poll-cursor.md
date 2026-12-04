# 0016 — Compound, overlapping poll cursor

- Status: Accepted
- Date: 2026-12-04

## Context

Many systems expose changes only through "list records updated since X". A cursor of just
`updated_at > last_seen` loses records in three common ways:
- several records share the last timestamp, and the page ended among them;
- the system's clock or index commits records with timestamps slightly in the past (replica lag,
  long-running transactions);
- timestamps have only second precision.

Re-reading everything every time is correct but too expensive.

## Decision

- The cursor is the **compound pair `(updated_at, id)`**, compared lexicographically, so ties on
  `updated_at` resolve deterministically by id and pagination never skips or repeats inside a tie.
- Each poll starts from **`cursor.updated_at − overlap`** (configurable per connector, default 2
  minutes) and reads forward. Records at or before the cursor within the overlap are expected
  duplicates.
- **Deduplication** happens at ingest against the change log, keyed by
  `(connection, entity, external_id, version or content hash)`, so re-reading the overlap creates no
  new changes.
- The cursor advances only after the page's changes are durably appended to the change log, in the
  same transaction. A crash re-reads the page; it never skips it.
- Cursors are opaque to the engine. The SDK's `Cursor` type serialises whatever a connector needs,
  and the compound form is the provided default.
- Reconciliation (M5) catches anything that slips past even this, such as a system that backdates
  timestamps.

## Consequences

Positive:
- No lost changes from ties, coarse precision or modest clock skew.
- Crash-safe: cursor and change log advance atomically.
- Property-testable with hypothesis: random timestamp ties, out-of-order commits and page boundaries
  must yield every record exactly once after deduplication.

Negative:
- The overlap re-reads some records each poll (bounded API cost).
- Dedupe needs an index on the change log's natural key.
- Lag larger than the overlap window can still slip through; reconciliation is the backstop, and the
  window is tunable per connector.

## Alternatives considered

| Alternative | Why not |
|---|---|
| `updated_at > cursor` only | Loses ties and late-committed rows |
| `updated_at >= cursor` | Repeats the boundary forever and still misses late commits |
| Numeric id cursor | Only works for append-only data; misses updates |
| Full re-scan each poll | Correct but expensive; that's the reconciler's job, run rarely |
