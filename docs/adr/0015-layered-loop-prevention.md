# 0015 — Layered loop prevention

- Status: Accepted
- Date: 2026-12-04

## Context

In two-way sync, Synitree's write to B shows up as a change in B's feed. Unless it's recognised as an
echo, it gets planned back to A, whose feed then shows it again, and so on: ping-pong. No single
technique catches every echo across all external systems. Some can't store custom metadata. Some
rewrite values on save (trimming, normalising). Some batch or reorder their change feeds.

## Decision

Apply three independent layers, cheapest first. A change is dropped as an echo if any layer matches.

1. **Origin tagging**: if the destination supports a custom field, header or comment marker, the
   connector writes Synitree's write id on every write. Incoming changes carrying a known write id from
   this pair are echoes.
2. **Write receipts**: after each successful write, store a receipt
   `(connection, entity, external_id, returned_version_or_etag, written_at)`. An incoming change whose
   version matches a receipt is an echo. Receipts expire after a configurable window.
3. **Content hash**: map the incoming record to the pair's normalised form and hash it. If it equals the
   base snapshot hash (ADR-0014), nothing meaningful changed and the change is dropped, whatever caused
   it.

- Each drop is counted by layer (`synitree_echo_dropped_total{layer}`), so we can see which layers a
  connector actually relies on.
- The planner never plans a write whose result would equal the destination's last known state.

## Consequences

Positive:
- Works across systems with very different capabilities; each layer covers another's blind spots.
- Layer 3 also absorbs harmless churn (touch-only updates, reordered fields).
- Echo handling is observable rather than magic.

Negative:
- Three mechanisms to implement and test. The conformance suite has echo scenarios per layer.
- Normalisation must be exact, or layer 3 misses echoes (benign: one extra no-op write) or drops real
  changes (harmful). Mapping normalisers are property-tested for idempotence.
- Receipts add a table and a retention job.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Origin tagging only | Many systems can't store a marker |
| Time-window suppression after each write | Drops genuine human edits made right after a sync |
| Hash only | Systems that rewrite values on save cause one bounce per write before converging |
| One-way sync only | Avoids the problem by refusing the feature |
