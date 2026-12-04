# 0014 — Three-way merge on stored base snapshots

- Status: Accepted
- Date: 2026-12-04

## Context

In two-way sync, the same record can change on both sides between syncs. Comparing A to B tells you
they differ, but not who changed what. Last-writer-wins by timestamp needs comparable clocks across
unrelated systems, which they don't have, and it discards one side's edits wholesale even when they
touched different fields.

## Decision

- After each successful sync of a record, store the **base snapshot**: the mapped, normalised field
  values both sides agreed on, plus a content hash, in the identity-map row.
- When a change arrives, compute per-field diffs **base → A** and **base → B**:
  - field changed on one side only → take that side;
  - field changed on both to the same value → no conflict;
  - field changed on both to different values → **conflict on that field**.
- Each sync pair has a **policy per field** (with a pair-wide default):
  - `prefer_a` / `prefer_b`;
  - `latest_observed`: the change Synitree observed most recently wins, by Synitree's own clock,
    never the systems' timestamps;
  - `manual`: open a conflict record, hold that field and sync the rest.
- Collections (labels, tags) merge as sets: additions and removals from both sides apply, and an
  add/remove of the same element is a conflict.
- The merge is a **pure function** in `dataplane.conflicts.domain` and is tested with hypothesis
  properties: merge(base, x, x) == x; merge(base, base, b) == b; symmetry under swapped policy;
  idempotence.

## Consequences

Positive:
- Non-overlapping edits merge automatically; real conflicts are rare and field-scoped.
- No reliance on clock agreement between external systems.
- Deterministic, pure and property-tested, which makes it the most testable part of the system.

Negative:
- Base snapshots cost storage per synced record. Bounded by storing mapped fields only.
- If the base is lost or stale (for example after a restore), the first merge degrades to a two-way
  comparison. Reconciliation rebuilds bases.
- Manual conflicts need an API and UI, and someone to resolve them.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Last-writer-wins by source timestamps | Clocks disagree; whole-record overwrite loses edits |
| Two-way diff without base | Can't tell which side changed a field |
| CRDTs | External systems aren't CRDTs; we only see snapshots and change feeds |
| Operational transforms | Needs operation streams that REST APIs don't provide |
| Always manual | Turns routine non-overlapping edits into human work |
