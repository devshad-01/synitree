# 0013 — In-process connector SDK, discovered through entry points

- Status: Accepted
- Date: 2026-12-04

## Context

The engine has to stay generic: it knows records, changes, cursors and errors, never "issues" or
"user stories". Each external system needs an adapter, and people other than the core developer should
be able to write one. Adapters have to be testable against a shared definition of "correct" (ordering,
cursors, idempotency, error classification).

## Decision

- The contract is the **`synitree-sdk`** package (ADR-0004):
  - `Connector`, a `typing.Protocol` with async methods: `capabilities()`, `entities()`,
    `changes(entity, cursor)`, `get`, `upsert(…, idempotency_key)`, `delete`, `list` (for
    reconciliation);
  - frozen dataclasses for `Record`, `ChangeEvent`, `EntitySchema` and `Cursor`;
  - the error taxonomy: `RetryableError`, `PermanentError`, `RateLimitedError`, `AuthFailedError`;
  - `synitree_sdk.testing.conformance`, a pytest-usable conformance suite every connector must pass,
    including injected faults (lost responses, duplicate pages, clock skew in timestamps).
- Connectors run **in process**, as async code on the worker's loop, with egress through the SSRF-safe
  client (ADR-0017) that the engine passes in.
- Discovery uses **Python entry points**, group `synitree.connectors`:
  `fake = "synitree.connectors.fake:FakeConnector"`. Built-ins register the same way as third-party
  packages, so there is one code path.
- The engine depends only on the protocol; connectors depend only on the SDK and the egress port
  (import-linter enforces this).

## Consequences

Positive:
- New systems are added without touching the engine, as separately installable packages.
- One conformance suite defines correctness for all connectors.
- No process boundary: low latency and simple debugging.

Negative:
- A buggy connector can block the loop or crash the worker. Mitigated by timeouts around every
  connector call, ruff's async rules and conformance tests. Untrusted connectors would need isolation.
- SDK changes ripple to every connector; versioned with care, additive by default.
- Entry points are resolved at start-up; adding a connector needs a restart.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Out-of-process plugins (gRPC, subprocess) | Isolation and polyglot support at the cost of latency and operational weight; a later option |
| Hard-coded registry dict | Built-ins and third parties would register differently |
| Abstract base classes instead of Protocol | Forces inheritance from the SDK; Protocol allows structural conformance and easy fakes |
| Declarative connectors (YAML HTTP mappings) | Can't express pagination quirks, idempotency strategies or custom auth well |
