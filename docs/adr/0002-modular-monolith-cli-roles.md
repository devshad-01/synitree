# 0002 — Modular monolith, one package, CLI roles

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree has a control-plane API, webhook ingestion, pollers, a planner, delivery workers and a
reconciler. They scale differently: the API by request rate, workers by queue depth and the number of
connected systems. They also share data and invariants. The planner must write to the outbox in the
same transaction that records the change it planned from, for example.

There is one developer. Operational simplicity is worth a lot.

## Decision

Build one Python package, `synitree`, with one console script and a Typer subcommand per role:

| Command | Runs |
|---|---|
| `synitree serve` | Public API (FastAPI) plus the admin listener |
| `synitree worker` | Data-plane loops (pollers, planner, delivery, reconciler) plus the admin listener |
| `synitree migrate up\|down\|status` | Alembic migrations as the owner role |
| `synitree healthcheck` | Exits 0 when the local admin listener reports ready; used by container health checks |
| `synitree version` | Build information |

- Both long-running roles expose the same admin listener (`/livez`, `/readyz`, `/metrics`) on a
  separate port from the API, so probes and scraping never compete with tenant traffic.
- Module boundaries are Python packages (bounded contexts), not network hops. The dependency rule is
  enforced by import-linter (ADR-0005).
- Roles are assembled in one composition root (`synitree.bootstrap`). It is the only package that knows
  every adapter.
- One container image runs every role; the command selects it.

## Consequences

Positive:
- One build, one image, one version. There are no internal network contracts to keep in sync.
- Transactions can span components where correctness requires it, such as planner plus outbox insert.
- Roles still scale independently: run more `worker` replicas without more `serve` replicas.

Negative:
- A defect in shared code affects every role. Contained by tests and the layered architecture.
- The compiler won't stop one context reaching into another's internals; import-linter has to.
- A worker image carries API dependencies it doesn't use. Acceptable at this size.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Microservices (api, ingest, delivery, …) | Network hops and distributed transactions for no benefit at this scale; heavy to operate alone |
| One process running everything | Can't scale delivery independently of the API |
| Separate packages per role | Duplicated wiring and versioning; the boundaries that matter are contexts, not roles |
| Celery/RQ workers for the data plane | Adds a broker and a second execution model; see ADR-0009 |
