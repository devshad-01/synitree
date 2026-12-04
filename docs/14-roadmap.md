# 14 — Roadmap

Status: Implemented (M0); later milestones are Design

Each milestone ends with green CI, updated docs and a CHANGELOG entry. Exit criteria are tests or measurements, never "the feature exists". One milestone at a time.

| # | Milestone | Status | Scope | Exit criteria |
|---|---|---|---|---|
| **M0** | Foundation | **Done (2026-12-04)** | uv workspace and SDK package; config, logging, DB pools, `TenantUnitOfWork`; Alembic migrations with roles and RLS; health endpoints; HTTP edge with RFC 9457 problems; supervisor and CLI roles; Makefile, compose, Dockerfile, CI; all design docs and ADRs | `make up && make test` green; `/livez` and `/readyz` work; the RLS test proves an unset tenant sees 0 rows as `synitree_app`; CI defined; docs 00–16 and ADRs 0001–0022 written |
| **M1** | Control plane | **Done (2026-12-04)** | Tenants, API keys, connections with envelope-encrypted credentials, sync pairs, rate limits, per-context import-linter contracts | E2E: create key → connections → pair through the API; cross-tenant access fails closed; credentials unreadable in the database without the key |
| **M2** | One-way sync | In progress: connector SDK, fake connector, conformance suite, registry and mapping execution done | SDK, `fake` connector, conformance suite, polling ingest with compound cursor, identity map, mapping, planner, outbox, basic delivery; Gitea → Taiga | A record is created on the destination exactly once across worker restarts |
| **M3** | Reliability | Planned | Head-of-line claiming, leases and fencing, retries with jitter, DLQ and replay, breaker with `paused_until`, SSRF-safe egress, chaos harness | 1,000 randomized chaos runs: no loss, no duplicates, no zombie commits, per-record order kept, convergence |
| **M4** | Two-way sync | Planned | Signed webhooks, layered loop prevention, conflict detection, three-way merge, manual conflict API | Concurrent-edit and echo scenarios pass; no ping-pong |
| **M5** | Reconciliation and observability | Planned | Reconciler, drift report, OpenTelemetry traces, data-plane metrics, dashboards, SLOs | Injected missed-webhook drift is detected and repaired; dashboards show it |
| **M6** | Scale and proof | Planned | Load tests, per-tenant fairness, profiling, horizontal workers | [benchmarks.md](benchmarks.md) published with method and numbers |
| **M7** | Polish | Planned | README demo, demo script, technical write-ups, `v0.1.0` | A new user runs the demo in under 5 minutes |

## Later (unscheduled)

- ERPNext connector (open-source system), once the core is stable.
- Out-of-process connector plugins.
- CEL expressions in mappings.
- KMS-backed key provider.
- An optional message broker behind the delivery interface, only if M6 benchmarks justify it ([ADR-0009](adr/0009-postgres-outbox-and-skip-locked.md)).
