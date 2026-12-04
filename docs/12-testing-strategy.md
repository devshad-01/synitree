# 12 — Testing strategy

Status: Implemented (M0) for unit, integration, e2e and contract layers; Design — property-based and chaos suites land in M2–M4

A sync engine's bugs are rarely in the happy path. They live in retries, races, partial failures and clocks. The suite is built to make those cases cheap to write and deterministic to run. See [ADR-0021](adr/0021-testing-pytest-hypothesis-testcontainers.md).

## The pyramid

```mermaid
flowchart TB
    chaos["chaos — 1,000 randomized fault runs (M3)"]
    e2e["e2e — the real process over HTTP"]
    integration["integration — real PostgreSQL 17, real roles"]
    contract["contract — OpenAPI snapshot, connector conformance"]
    unit["unit + property — pure logic, in-process ASGI, FakeClock"]
    chaos --- e2e --- integration --- contract --- unit
```

| Layer | Directory / marker | Proves | Speed |
|---|---|---|---|
| Unit | `tests/unit` | Domain rules, config validation, middleware, problem mapping, supervisor behaviour | ~2 s total, no Docker |
| Property | `tests/unit` (hypothesis) | Invariants over generated inputs: merge, cursor, planner | seconds |
| Contract | `tests/contract` | The committed `api/openapi.json` matches the code; every connector passes the SDK conformance suite | seconds |
| Integration | `tests/integration` (`integration`) | SQL, migrations, RLS and locking behave as designed on the real engine | ~20 s including container start |
| End to end | `tests/e2e` (`e2e`) | The CLI starts, serves probes and problems, passes `healthcheck` and exits 0 on SIGTERM | ~10 s |
| Chaos | `tests/chaos` (`chaos`) | Delivery guarantees hold under injected faults | minutes; nightly and before releases |

Markers follow directories automatically (`tests/conftest.py`), so `make test-unit` can't accidentally include a test that needs Docker.

## What M0 proves today

- **Isolation:** an unscoped `synitree_app` connection sees 0 tenants; a tenant sees only itself; a cross-tenant insert fails with a row-level-security error; `app.tenant_id` doesn't survive the transaction; a failed unit of work rolls back.
- **Migrations:** upgrade → downgrade to base → upgrade round trip; `tenants` has both RLS flags set.
- **HTTP edge:** request ids generated, accepted only when safe, echoed; domain errors, validation errors, 404/405, 413 (declared and streamed) and crashes all become RFC 9457 bodies; metrics are labelled by route template.
- **Lifecycle:** services drain on stop; the first failure stops the rest; a service returning early stops the rest; the shutdown deadline cancels stragglers; outer cancellation propagates.

## Fixtures

- **PostgreSQL:** one `postgres:17-alpine` container per session from `testcontainers.community.postgres`, with `deploy/postgres/init` mounted as the init directory. Tests run against the same three roles production uses; there is no test-only superuser shortcut.
- **Time:** anything that schedules work takes a `Clock`. Tests pass `FakeClock` and call `advance()`, so a 30-minute backoff is tested in microseconds with no sleeps.
- **HTTP:** API tests use `httpx.ASGITransport` in-process. Connector tests use `respx` to stub external APIs.
- **Isolation between tests:** tests create uniquely named tenants instead of truncating, so they can share one migrated database.

## Property-based tests (M2–M4)

hypothesis generates the cases people forget.

| Subject | Properties |
|---|---|
| Three-way merge ([ADR-0014](adr/0014-three-way-merge-base-snapshots.md)) | `merge(b, b, x) == x`; symmetric for non-conflicting fields; a field changed on one side only never conflicts; merging is idempotent |
| Compound overlapping cursor ([ADR-0016](adr/0016-compound-overlapping-poll-cursor.md)) | For any interleaving of updates sharing timestamps, polling with overlap and dedup sees every change at least once and emits none twice |
| Planner | The plan for a change is deterministic given the identity map and base snapshot; applying a plan twice produces the same outbox rows (idempotency keys) |
| Mapping | Round-trip `A → B → A` is lossless for fields declared bidirectional |

## Chaos harness (M3)

The `fake` connector is an in-memory external system with programmable faults. Each run draws a random seed, a random workload (creates, updates, deletes across records) and a random fault schedule, then runs real workers against real PostgreSQL until quiescent.

**Injected faults**

| Fault | Models |
|---|---|
| Timeout before the destination processes the request | Network loss on the way in |
| **Commit-then-drop-response** | The destination applied the write but the response was lost; the worker must retry safely |
| 5xx and 429 bursts | Overload, rate limits |
| Slow responses beyond the lease | Worker loses its lease mid-call |
| Duplicate and reordered change events | At-least-once sources, webhook storms |
| Worker crash between claim and commit | Process restarts |

**Invariants checked after every run**

1. **No loss:** every source change is reflected at the destination or in the DLQ with a reason.
2. **No duplicates** beyond what idempotency keys absorb: the destination holds exactly one record per source record.
3. **No zombie commits:** a worker whose lease was taken over never commits; fencing tokens reject it ([ADR-0012](adr/0012-lease-fencing-tokens.md)).
4. **Per-record order:** a record's updates are applied in capture order ([ADR-0011](adr/0011-head-of-line-claiming-anti-join.md)).
5. **Convergence:** with faults switched off, both sides reach the same state.

The M3 exit criterion is 1,000 consecutive randomized runs with all invariants holding. A failing seed is replayed exactly with `pytest tests/chaos --seed=<n>`, and fixed bugs keep their seed as a regression test.

## Gates

| Gate | Where |
|---|---|
| ruff, mypy `--strict` (source and tests), import-linter, deptry | CI `quality` job, pre-commit |
| Full suite with branch coverage ≥ 85%, including the e2e subprocess | CI `test` job |
| OpenAPI snapshot unchanged | `tests/contract/test_openapi_snapshot.py` |
| No known vulnerabilities | CI `security` job |
