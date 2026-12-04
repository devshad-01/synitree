# 07 — Connector SDK

Status: Implemented (M2, slice 1): the contract, the `fake` connector, the conformance suite and the registry. Real connectors (Gitea, Taiga) follow later in M2; webhooks (M4) and full listing for reconciliation (M5) extend the contract additively.

## Purpose

A connector adapts one external system's API to a small, typed contract. The core never knows about any specific system; connectors never know about tenants, the outbox or merges. The contract lives in a separate distribution, `synitree-sdk` (`packages/synitree-sdk`), with **no runtime dependencies** and no imports from `synitree` ([ADR-0004](adr/0004-uv-workspace-and-sdk-package.md), enforced by import-linter). Connectors run in-process and are discovered through Python entry points ([ADR-0013](adr/0013-in-process-sdk-entry-points.md)).

## Package layout

```
synitree_sdk/
├── __init__.py          # the public API and ENTRY_POINT_GROUP
├── connector.py         # Connector Protocol, Capabilities, ConnectorContext
├── records.py           # Record, WriteResult, ChangeQuery, EntitySchema, FieldSpec
├── errors.py            # error taxonomy
└── testing/
    └── conformance.py   # the pytest suite every connector must pass (extra: synitree-sdk[testing])
```

## Data types

All value types are frozen, slotted dataclasses.

```python
@dataclass(frozen=True, slots=True)
class Record:
    id: str  # the source system's id
    version: str  # opaque; changes whenever the record changes
    updated_at: datetime  # must be timezone-aware
    fields: Mapping[str, JSONValue]
    deleted: bool = False  # a tombstone, for systems that report deletions


@dataclass(frozen=True, slots=True)
class ChangeQuery:
    since: datetime | None
    after_id: str | None
    limit: int

    def admits(self, record: Record) -> bool: ...  # the reference semantics


@dataclass(frozen=True, slots=True)
class Capabilities:
    entities: frozenset[str]
    can_delete: bool = True
    supports_idempotency_key: bool = False  # else retried creates are found by sync key
    max_page_size: int = 100
```

## The contract

```python
class Connector(Protocol):
    """One instance per connection."""

    name: ClassVar[str]

    def capabilities(self) -> Capabilities: ...
    def schema(self, entity: str) -> EntitySchema: ...

    async def changes(self, entity: str, query: ChangeQuery) -> list[Record]:
        """Records matching the query, ordered by (updated_at, id), at most query.limit."""

    async def get(self, entity: str, record_id: str) -> Record | None: ...
    async def find_by_sync_key(self, entity: str, sync_key: str) -> Record | None: ...

    async def upsert(
        self,
        entity: str,
        fields: Mapping[str, JSONValue],
        *,
        record_id: str | None,  # None creates
        expected_version: str | None,
        idempotency_key: str,
        sync_key: str,  # stable across retries; stored on create if the system lacks idempotency keys
    ) -> WriteResult: ...

    async def delete(self, entity: str, record_id: str, *, idempotency_key: str) -> None: ...
```

A connector is constructed from a `ConnectorContext` holding its base URL, decrypted config and credentials, an SSRF-safe `httpx.AsyncClient` ([ADR-0017](adr/0017-ssrf-safe-egress.md)) and a `now()` callable. Connectors don't create HTTP clients, read the environment or keep global state. The SDK refers to `httpx` only under `TYPE_CHECKING`, so it stays dependency-free.

### Who owns the poll cursor

Connectors answer one question: *which records come after this point, oldest first?* `ChangeQuery` has two forms:

| Form | Returns |
|---|---|
| `since=t, after_id=None` | `updated_at >= t` |
| `since=t, after_id=i` | `(updated_at, id) > (t, i)`, comparing ids as plain strings |

The **core** decides which form to send and owns the overlap window ([05-sync-semantics.md](05-sync-semantics.md#compound-overlapping-poll-cursor)): strict `(t, id)` paging while catching up, and the overlap re-read only once a page comes back short. Leaving that to each connector invites a subtle bug: if more records than one page fall inside the overlap window, a naive cursor re-reads the same page forever. APIs that can only filter by timestamp fetch `updated_at >= since` and apply `ChangeQuery.admits` locally.

### Rules connectors must follow

| Rule | Why |
|---|---|
| `upsert` with the same `idempotency_key` has the same effect as once | At-least-once delivery depends on it ([ADR-0010](adr/0010-at-least-once-idempotent-connectors.md)) |
| Without native idempotency keys, store `sync_key` on create and make `find_by_sync_key` find it | The core checks it before re-creating after a lost response |
| Honour `expected_version`; raise `ConflictError` on mismatch | Lets the planner re-plan instead of overwriting |
| `changes` returns records in non-decreasing `(updated_at, id)` order | The cursor relies on it |
| Every network call goes through the provided client | Egress policy, timeouts, tracing |
| Classify every failure into the taxonomy below | Retry and breaker behaviour depend on it |

## Error taxonomy

| Class | Meaning | Delivery engine reaction |
|---|---|---|
| `RetryableError` | Timeouts, 5xx, resets | Back off and retry |
| `RateLimitedError(retry_after)` | 429 | Retry after the hint |
| `PermanentError` | Invalid data, unsupported operation | Dead-letter |
| `ConflictError` | `expected_version` mismatch | Re-plan from fresh state |
| `NotFoundError` | The record is gone | Per the pair's delete policy |
| `AuthError` | Credentials rejected | Pause the endpoint; needs a human |

Anything else a connector raises is treated as retryable. Details are in [06-delivery-engine.md](06-delivery-engine.md#retries).

## Registration

Connectors register under the entry-point group `synitree.connectors`:

```toml
[project.entry-points."synitree.connectors"]
fake = "synitree.connectors.fake:FakeConnector"
```

`ConnectorRegistry.discover()` loads the group at start-up and checks each class: it must be a class, declare `name` equal to its entry-point name, and implement every method of the contract. A broken connector fails start-up loudly instead of failing a sync at 3 a.m. Built-in connectors register exactly like third-party ones. **Test-only connectors** (`fake`) are installed but hidden unless the registry is built with `include_test_only=True`.

## The fake connector

`synitree.connectors.fake` is an in-memory external system (`FakeSystem`) plus a connector that talks to it like an API. Systems are addressed by `config["system"]`, so several connectors and worker restarts in one test process share remote state. Fault injection drives the chaos harness:

| Fault | Effect |
|---|---|
| `fail_before` | The call errors; nothing changes |
| `fail_after` | The write is **applied, then the response is lost**: the case idempotency exists for |
| `rate_limit`, `permanent`, `auth` | Raise the matching error class |

`config["idempotency"] = False` makes it behave like a system without idempotency keys, exercising the sync-key path. `FakeSystem.seed()` simulates edits made directly in the remote system.

## Conformance suite

`synitree_sdk.testing.conformance.ConnectorConformance` is a pytest base class. Connector authors subclass it and provide a `connector` fixture:

```python
class TestGitea(ConnectorConformance):
    entity = "issue"

    @pytest.fixture
    def connector(self, gitea_sandbox) -> Connector: ...
```

It checks capabilities and schema, the create → get → update → delete round trip, that a retried create isn't duplicated (by idempotency key, and always by sync key), that a stale `expected_version` raises `ConflictError`, that paging through `changes` is ordered with no repeats and no skips, and that a missing record reads as `None`. The fake passes it in three configurations: with idempotency keys, with sync keys only, and with a frozen clock where every record shares one timestamp, so paging rests entirely on the id tie-break.

## Out of process (later)

Untrusted or non-Python connectors would need process isolation (a subprocess speaking JSON-RPC over stdio, or gRPC). The protocol is deliberately serialisable, so that move is additive. It's unscheduled ([14-roadmap.md](14-roadmap.md)).
