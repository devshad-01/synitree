# 0021 — Testing with pytest, hypothesis, testcontainers and an injected clock

- Status: Accepted
- Date: 2026-12-04

## Context

Synitree's value is its guarantees: isolation, ordering, no lost and no duplicated outcomes,
convergence. These involve real Postgres behaviour (RLS, `SKIP LOCKED`, transaction scoping), time
(retries, leases, backoff) and adversarial interleavings. Mocking the database would test our
assumptions about Postgres, not Postgres. Sleeping in tests to wait for timers makes them slow and
flaky.

## Decision

- **pytest** with **pytest-asyncio** (`asyncio_mode = "auto"`, session-scoped loop), `--strict-markers`,
  `--strict-config`, and warnings treated as errors.
- **Markers follow directories** (`tests/unit`, `tests/integration`, `tests/e2e`, `tests/chaos`,
  `tests/contract`), applied by a collection hook, so a misplaced test can't skip its marker.
- **testcontainers**: one **PostgreSQL 17** container per test session, initialised with the **same**
  `deploy/postgres/init/01-roles.sh` production uses, then migrated through `synitree migrate`'s code
  path. RLS is tested as the real `synitree_app` role.
- **hypothesis** for properties: the three-way merge (ADR-0014), cursor pagination with ties and late
  commits (ADR-0016), mapping normaliser idempotence, and the M3 chaos harness (randomised fault
  schedules against the fake connector).
- **respx** for HTTP-level connector and egress tests.
- **Injected time**: code that schedules takes a `Clock` (`synitree.shared.clock`); tests use
  `FakeClock` and advance it. No test sleeps to wait for business timers.
- **e2e** tests run the real `synitree serve` process: probes, problem responses, healthcheck, SIGTERM
  exits 0.
- **Coverage** is branch coverage with an **85% gate**, including subprocesses (coverage's subprocess
  patch), so the e2e process counts. Migration scripts are omitted from the measurement because Alembic
  loads them by path; the migration round-trip test exercises them.
- Tests are type-checked with mypy strict like the source.

## Consequences

Positive:
- Tests prove properties against the real engine and database, not against mocks.
- Deterministic time makes retry and lease tests fast and stable.
- Local runs and CI behave the same: both use testcontainers.

Negative:
- Integration tests need Docker and take seconds to start. Mitigated by one container per session and
  a fast unit tier (`make test-unit`).
- Hypothesis failures need careful reading; shrunk examples are saved in the database for replay.
- A coverage gate can be gamed. It's a floor, not the goal; property and chaos tests carry the weight.

## Alternatives considered

| Alternative | Why not |
|---|---|
| SQLite in tests | No RLS, no `SKIP LOCKED`, different transaction semantics |
| Mocked repositories only | Can't catch SQL, privilege or isolation bugs |
| docker-compose-managed test DB | Works, but state leaks between runs and setup lives outside the test code |
| freezegun / time-machine | Patching globals is brittle with asyncio loops; an injected clock is explicit |
| unittest | Less expressive fixtures and parametrisation; pytest is the ecosystem default |
