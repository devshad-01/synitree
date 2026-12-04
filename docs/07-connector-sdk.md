# 07 — Connector SDK

Status: Design — lands in M2. The `synitree-sdk` package exists as an empty, typed workspace member (M0).

## Purpose

A connector adapts one external system's API to a small, typed contract. The core never knows about any specific system; connectors never know about tenants, the outbox or merges. The contract lives in a separate distribution, `synitree-sdk` (`packages/synitree-sdk`), which imports nothing from `synitree` ([ADR-0004](adr/0004-uv-workspace-and-sdk-package.md), enforced by import-linter). Connectors run in-process and are discovered through Python entry points ([ADR-0013](adr/0013-in-process-sdk-entry-points.md)).

## Package layout

```
synitree_sdk/
├── __init__.py          # re-exports the public API
├── connector.py         # Connector Protocol, Capabilities, ConnectorContext
├── records.py           # Record, ChangeEvent, EntitySchema, FieldSpec, Page
├── cursor.py            # PollCursor (compound overlapping cursor)
├── errors.py            # error taxonomy
└── testing/
    └── conformance.py   # reusable pytest suite every connector must pass
```

## Data types

All value types are frozen, slotted dataclasses: hashable, immutable and cheap.

```python
@dataclass(frozen=True, slots=True)
class Record:
    id: str  # the source system's id
    version: str  # opaque; changes whenever the record changes
    updated_at: datetime  # tz-aware UTC
    fields: Mapping[str, JSONValue]
    deleted: bool = False


@dataclass(frozen=True, slots=True)
class ChangeEvent:
    record: Record
    kind: Literal["upsert", "delete"]


@dataclass(frozen=True, slots=True)
class WriteResult:
    id: str
    version: str


@dataclass(frozen=True, slots=True)
class Capabilities:
    entities: frozenset[str]
    can_delete: bool
    supports_idempotency_header: bool  # else the core stores the sync key in a field
    supports_webhooks: bool
    max_page_size: int
```

## The contract

```python
class Connector(Protocol):
    """One instance per connection. Must be safe to call concurrently."""

    name: ClassVar[str]

    def capabilities(self) -> Capabilities: ...

    def schema(self, entity: str) -> EntitySchema: ...

    async def changes(self, entity: str, cursor: PollCursor | None, limit: int) -> ChangePage:
        """Records changed at or after the cursor's window, oldest first, plus the next cursor."""

    async def get(self, entity: str, record_id: str) -> Record | None: ...

    async def find_by_sync_key(self, entity: str, sync_key: str) -> Record | None:
        """Used before create when the system has no idempotency header."""

    async def upsert(
        self,
        entity: str,
        fields: Mapping[str, JSONValue],
        *,
        record_id: str | None,
        expected_version: str | None,
        idempotency_key: str,
    ) -> WriteResult: ...

    async def delete(self, entity: str, record_id: str, *, idempotency_key: str) -> None: ...

    async def list(self, entity: str, page: PageToken | None, limit: int) -> RecordPage:
        """Full listing for reconciliation."""

    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> list[ChangeEvent]:
        """Raise AuthError if the signature is invalid. Optional capability."""
```

A connector is constructed by the core with a `ConnectorContext` holding its decrypted config and credentials, an SSRF-safe `httpx.AsyncClient` ([ADR-0017](adr/0017-ssrf-safe-egress.md)), a `Clock` and a logger. Connectors must not create their own HTTP clients, read the environment or keep global state.

### Rules connectors must follow

| Rule | Why |
|---|---|
| `upsert` with the same `idempotency_key` has the same effect as once | At-least-once delivery depends on it ([ADR-0010](adr/0010-at-least-once-idempotent-connectors.md)) |
| Honour `expected_version` when the API supports conditional writes; raise `ConflictError` on mismatch | Lets the planner re-plan instead of overwriting |
| `changes` returns records in non-decreasing `(updated_at, id)` order | The compound cursor relies on it |
| Every network call goes through the provided client | Egress policy, timeouts, tracing |
| Classify every failure into the taxonomy below | Retry and breaker behaviour depend on it |

## Error taxonomy

```python
class ConnectorError(Exception): ...


class RetryableError(ConnectorError): ...  # timeouts, 5xx, resets


class RateLimitedError(RetryableError):
    def __init__(self, message: str, retry_after: float | None) -> None: ...


class PermanentError(ConnectorError): ...  # invalid data, unsupported op


class ConflictError(PermanentError): ...  # expected_version mismatch


class NotFoundError(PermanentError): ...


class AuthError(ConnectorError): ...  # credentials rejected
```

How the delivery engine reacts to each is in [06-delivery-engine.md](06-delivery-engine.md#retries).

## Registration

Connectors register under the entry-point group `synitree.connectors`:

```toml
# pyproject.toml of a connector distribution
[project.entry-points."synitree.connectors"]
gitea = "synitree.connectors.gitea:GiteaConnector"
```

At start-up the core loads the group with `importlib.metadata.entry_points(group="synitree.connectors")`, checks each class against the `Connector` protocol and its declared `name`, and builds a registry. Built-in connectors register the same way as third-party ones; nothing is special-cased. Connections reference connectors by entry-point name.

## Conformance suite

`synitree_sdk.testing.conformance` is a pytest base class connector authors subclass with a factory and a sandbox:

```python
class TestGitea(ConnectorConformance):
    entity = "issue"

    @pytest.fixture
    async def connector(self, gitea_container) -> Connector: ...
```

It checks, against a real or containerised instance:

- create → get → update → delete round trip,
- repeated `upsert` with one idempotency key creates one record,
- `changes` ordering and cursor resumption across pages, including equal timestamps,
- `expected_version` mismatch raises `ConflictError`,
- error classification for 404, 401, 429 (with `retry_after`) and 5xx using `respx`-stubbed responses,
- `verify_webhook` rejects tampered bodies and old timestamps.

The `fake` connector passes the same suite and adds fault injection for the chaos harness.

## Out of process (later)

Untrusted or non-Python connectors would need process isolation (a subprocess speaking JSON-RPC over stdio, or gRPC). The protocol above is deliberately serialisable, so that move is additive. It's unscheduled ([14-roadmap.md](14-roadmap.md)).
