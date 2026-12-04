# 0001 — Record architecture decisions

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree makes many decisions whose reasons aren't visible in the code: why the queue is a Postgres
table, why delivery is at-least-once, why the domain layer can't import FastAPI. Without a written
record, each one gets re-argued, or quietly reversed by someone who didn't know the reason.

The project is built in public as a portfolio piece. A reviewer should be able to follow the reasoning
behind the design, not just the result.

## Decision

Record every architecturally significant decision as an Architecture Decision Record in `docs/adr/`,
using the MADR-style [template](0000-template.md).

- One decision per file, numbered sequentially: `NNNN-short-title.md`.
- A decision is significant if reversing it would touch more than one bounded context, change a
  guarantee in `docs/05-sync-semantics.md` or `docs/06-delivery-engine.md`, or change a dependency
  that shapes the code (framework, driver, test stack).
- Accepted ADRs are immutable. A change of mind is a new ADR that supersedes the old one; the old one
  gets a single status edit pointing forward, nothing else.
- Every ADR names the alternatives considered and the reason each lost.
- The index in [README.md](README.md) is updated in the same change.

## Consequences

Positive:
- Reasons survive the people and the moment that produced them.
- Reviews can point at an ADR instead of re-litigating a settled question.
- Superseded ADRs show how the design evolved, which is honest and useful.

Negative:
- Writing costs time. Mitigated by keeping ADRs short and only for significant decisions.
- ADRs can drift from the code. Mitigated by linking ADRs from code comments at the point where a
  decision is enforced, and by reviewing them with each milestone.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Design notes in a wiki | Lives apart from the code, unversioned with it, easy to lose |
| Long design doc only | Mixes many decisions; hard to supersede one without rewriting the rest |
| Commit messages | Scattered, unsearchable as a set, and can't carry alternatives well |
| No record | Decisions get reversed by accident |
