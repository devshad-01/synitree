# 05 — Sync semantics

Status: Design — one-way lands in M2, two-way in M4, reconciliation in M5.

This document defines what "in sync" means and how Synitree gets there. The delivery mechanics (outbox, leases, retries) are in [06-delivery-engine.md](06-delivery-engine.md).

## Model

A **sync pair** binds entity `E_a` on connection A to entity `E_b` on connection B. Each record on either side that participates is linked through the **identity map** to one **sync key** (`identity_map.id`). The canonical form of a record is its mapped representation ([08-mapping-spec.md](08-mapping-spec.md)), so both sides can be compared field by field.

**Convergence**: after changes stop and deliveries drain, for every sync key, `map_a_to_canonical(A) == map_b_to_canonical(B)` on all mapped fields, or an open conflict exists for that key.

## Change capture

| Source | Mechanism | Milestone |
|---|---|---|
| Poll | Connector `changes(entity, cursor)` returns records changed since the cursor | M2 |
| Webhook | Signed push, verified and normalised to the same `ChangeEvent` | M4 |
| Reconcile | Full or windowed listing compared against the identity map | M5 |

All sources write `change_events` through one ingest path with `UNIQUE (sync_pair_id, side, external_id, external_version)`. A record seen twice (overlapping polls, webhook + poll) is stored once.

### Compound overlapping poll cursor

Most APIs only filter by `updated_at >= t`. Naive cursors lose records that share the boundary timestamp or commit late (the source's clock or transaction ordering lags). Synitree's cursor is a pair plus an overlap window ([ADR-0016](adr/0016-compound-overlapping-poll-cursor.md)):

```python
@dataclass(frozen=True, slots=True)
class PollCursor:
    updated_at: datetime  # high-water mark
    last_id: str  # tie-breaker within the same timestamp
    overlap: timedelta  # re-read window, e.g. 2 minutes

    def query_from(self) -> datetime:
        return self.updated_at - self.overlap
```

1. Ask the source for records with `updated_at >= cursor.updated_at - overlap`, ordered by `(updated_at, id)` where the API allows it.
2. Ingest everything; the unique constraint drops what was already captured.
3. Advance to the max `(updated_at, id)` seen, **in the same transaction** as the inserts. A crash re-reads the page; it never skips it.
4. Never advance past `now() - overlap`, so late-committing records still fall inside the next window.

The cost is re-reading the overlap window on every poll. That is bounded and cheap compared with silent loss.

## Identity

- **First sight on A, no link**: plan `create` on B; on success write `b_id` into the identity row.
- **Creation idempotency**: the outbox row carries an idempotency key. Connectors that support idempotency headers pass it through; others store the sync key in a field on the destination (e.g. a hidden label or custom field) and look it up before creating. A retried create therefore finds the record instead of duplicating it ([ADR-0010](adr/0010-at-least-once-idempotent-connectors.md)).
- **Link discovery**: when a pair starts on two non-empty systems, an optional match rule (`match_on: ["email"]`) links existing records instead of creating duplicates.

## Ordering

Changes to one record are applied in capture order. The planner processes `change_events` per identity in `id` order, and delivery claims only the **head-of-line** outbox row per identity ([ADR-0011](adr/0011-head-of-line-claiming-anti-join.md)). Different records proceed in parallel. There is no global ordering, and none is promised.

Coalescing: if several changes for the same record are pending before planning, the planner takes the newest state and plans one write. Intermediate states of a record are not replayed; only its latest state matters.

## Loop prevention

In two-way sync, Synitree's write to B shows up as a change on B. Without care it is synced back to A, then to B, forever. Layered defence ([ADR-0015](adr/0015-layered-loop-prevention.md)):

| Layer | Check | Catches |
|---|---|---|
| 1. Written-hash | Canonical hash of the incoming change equals `b_written_hash` recorded when Synitree wrote B | The direct echo, even if the source bumps `updated_at` |
| 2. Version | `external_version` equals `b_version` Synitree recorded after its write | Echo when the payload was normalised by the source |
| 3. No-op | Mapped canonical form equals the base snapshot | Changes to unmapped fields only, or edits that revert |
| 4. Origin marker | Connector tags writes (e.g. a header or field) when the system supports it | Echoes arriving via webhooks before the outbox commit is visible |

Any layer suppressing a change marks it `planned` with reason `echo` or `noop`, so suppression is visible and counted (`synitree_changes_suppressed_total{reason}`).

## Conflicts

A conflict exists when both sides changed the same record since the last agreed state. Synitree keeps that agreed state as a **base snapshot** per sync key and performs a field-level three-way merge ([ADR-0014](adr/0014-three-way-merge-base-snapshots.md)):

```python
def merge(base: Fields, ours: Fields, theirs: Fields) -> MergeResult:
    merged, conflicts = {}, []
    for field in base.keys() | ours.keys() | theirs.keys():
        b, o, t = base.get(field), ours.get(field), theirs.get(field)
        if o == t:
            merged[field] = o  # same change, or no change
        elif o == b:
            merged[field] = t  # only theirs changed
        elif t == b:
            merged[field] = o  # only ours changed
        else:
            conflicts.append(field)  # both changed, differently
    return MergeResult(merged, conflicts)
```

`merge` is a pure function, property-tested with Hypothesis (idempotence, symmetry and "no change is lost when the fields don't overlap").

| Policy | When fields conflict |
|---|---|
| `merge_then_manual` (default) | Apply the non-conflicting merge to both sides; queue the conflicting fields in `conflicts` for a human |
| `prefer_a` / `prefer_b` | The named side wins for conflicting fields; logged |
| `last_writer_wins` | The newer `external_version` timestamp wins; offered but discouraged because clocks skew |

The base snapshot is updated only after **both** sides are confirmed to hold the merged state.

## Deletes

| `delete_policy` | Behaviour |
|---|---|
| `propagate` | Delete on the other side; tombstone the identity |
| `tombstone` (default) | Tombstone the identity, don't delete remotely; recreating on the source re-links |
| `ignore` | Only stop syncing that record |

Delete vs. concurrent update is a conflict under `merge_then_manual`.

## Reconciliation (M5)

Webhooks get dropped, polls miss records when APIs misbehave, and people edit data by hand. The reconciler periodically lists both sides (full or by window), compares against the identity map and the canonical forms, and classifies records:

| Finding | Repair |
|---|---|
| On A, unknown to the identity map | Ingest as a change (`origin = reconcile`) |
| Linked but missing on B | Re-plan create, or tombstone per delete policy |
| Linked, canonical forms differ, no pending work | Ingest the newer side as a change |
| Linked, differ, pending work exists | Leave it; the pipeline is still converging |

Repairs go through the normal planner, so loop prevention, conflicts and ordering still apply. Every run writes a `drift_reports` row.
