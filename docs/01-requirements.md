# 01 — Requirements

Status: Accepted. Each requirement names the milestone that proves it.

## Functional requirements

### Control plane

| ID | Requirement | Milestone |
|---|---|---|
| FR-01 | Create, read, update and list tenants. | M1 |
| FR-02 | Issue, list and revoke API keys scoped to one tenant; the secret is shown once and stored only as a hash. | M1 |
| FR-03 | Register connections to external systems with credentials encrypted at rest. | M1 |
| FR-04 | Define sync pairs: entity, the two connections, direction (one-way or two-way), field mapping and conflict policy. | M1 |
| FR-05 | Pause and resume a sync pair without losing captured changes. | M1 |

### Data plane

| ID | Requirement | Milestone |
|---|---|---|
| FR-10 | Capture changes by polling with a resumable cursor. | M2 |
| FR-11 | Capture changes from signed webhooks. | M4 |
| FR-12 | Map records between systems with declarative field rules, value tables and lookups. | M2 |
| FR-13 | Maintain an identity map linking each record to its twin on the other side. | M2 |
| FR-14 | Deliver planned writes through a transactional outbox with retries and a dead-letter queue. | M2–M3 |
| FR-15 | Replay dead-lettered deliveries, individually or in bulk. | M3 |
| FR-16 | Detect and suppress echoes of Synitree's own writes. | M4 |
| FR-17 | Detect concurrent edits; merge non-overlapping field changes; queue true conflicts for manual resolution. | M4 |
| FR-18 | Propagate deletes according to the pair's delete policy. | M4 |
| FR-19 | Reconcile both sides periodically, report drift and repair it. | M5 |

### Inspection

| ID | Requirement | Milestone |
|---|---|---|
| FR-30 | List deliveries and attempts with status, error and timing. | M3 |
| FR-31 | List open conflicts and resolve them through the API. | M4 |
| FR-32 | Show drift reports per sync pair. | M5 |

## Non-functional requirements

### Correctness

| ID | Requirement | Proof |
|---|---|---|
| NFR-01 | No captured change is lost: it is delivered or dead-lettered. | Chaos harness, M3 |
| NFR-02 | No duplicate record is created on a destination across retries, restarts and lease expiry. | Chaos harness, M3 |
| NFR-03 | Changes to the same record are applied in capture order. | Head-of-line claiming tests, M3 |
| NFR-04 | A worker whose lease expired cannot commit results ("zombie commit"). | Fencing-token tests, M3 |
| NFR-05 | Two-way pairs converge after concurrent edits stop. | Property tests, M4 |

### Isolation and security

| ID | Requirement | Proof |
|---|---|---|
| NFR-10 | A database session with no tenant set sees zero tenant rows. | RLS integration test, **M0 (done)** |
| NFR-11 | A tenant cannot read or write another tenant's rows, even with crafted IDs. | RLS integration test, **M0 (done)** |
| NFR-12 | Tenant scope never outlives its transaction on a pooled connection. | Integration test, **M0 (done)** |
| NFR-13 | Credentials are encrypted at rest with rotatable keys. | Unit + integration tests, M1 |
| NFR-14 | Outbound requests cannot reach private, loopback or metadata addresses (SSRF). | Egress tests, M3 |
| NFR-15 | Inbound webhooks are authenticated by signature and replay-protected. | M4 |
| NFR-16 | Secrets never appear in logs, errors or `repr`. | Config test, **M0 (done)** |

### Operability

| ID | Requirement | Proof |
|---|---|---|
| NFR-20 | Liveness and readiness probes on a separate admin listener. | **M0 (done)** |
| NFR-21 | Graceful shutdown within a configured deadline on SIGTERM. | E2E test, **M0 (done)** |
| NFR-22 | Structured JSON logs carrying request, tenant and trace ids. | M0 (request id), M5 (trace) |
| NFR-23 | Prometheus metrics with bounded label cardinality. | **M0 (HTTP)**, M5 (pipeline) |
| NFR-24 | One trace follows a change from capture to delivery, across retries. | M5 |
| NFR-25 | Workers scale horizontally with no coordinator beyond PostgreSQL row locks. | M6 |

### Performance (targets, measured in M6)

| ID | Target |
|---|---|
| NFR-30 | p95 change-to-delivery latency < 5 s on the healthy path. |
| NFR-31 | ≥ 200 deliveries/s per worker process against a fast fake connector. |
| NFR-32 | One noisy tenant cannot raise another tenant's p95 latency by more than 2×. |

## Constraints

- Python 3.14, PostgreSQL 17, one container image.
- Clean-room: designed only from public documentation and literature; see [provenance.md](provenance.md).
- AGPL-3.0 ([ADR-0022](adr/0022-agpl-3-0-license.md)).
