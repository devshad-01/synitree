"""The contract every connector implements. One instance serves one connection."""

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar, Protocol, runtime_checkable

from synitree_sdk.records import ChangeQuery, EntitySchema, JSONValue, Record, WriteResult

if TYPE_CHECKING:
    import httpx


@dataclass(frozen=True, slots=True)
class Capabilities:
    entities: frozenset[str]
    can_delete: bool = True
    # Without it, the core passes `sync_key` on create and finds retried creates by it.
    supports_idempotency_key: bool = False
    max_page_size: int = 100


@dataclass(frozen=True, slots=True)
class ConnectorContext:
    """Everything a connector may use. Connectors don't read the environment or make clients."""

    base_url: str
    config: Mapping[str, JSONValue]
    credentials: Mapping[str, str] = field(repr=False)
    http: httpx.AsyncClient | None = field(default=None, repr=False)
    now: Callable[[], dt.datetime] = field(default=lambda: dt.datetime.now(dt.UTC), repr=False)


@runtime_checkable
class Connector(Protocol):
    name: ClassVar[str]

    def capabilities(self) -> Capabilities: ...

    def schema(self, entity: str) -> EntitySchema: ...

    async def changes(self, entity: str, query: ChangeQuery) -> list[Record]:
        """Records matching `query`, ordered by `(updated_at, id)`, at most `query.limit`."""
        ...

    async def get(self, entity: str, record_id: str) -> Record | None: ...

    async def find_by_sync_key(self, entity: str, sync_key: str) -> Record | None:
        """The record created with this sync key, so a retried create isn't duplicated."""
        ...

    async def upsert(
        self,
        entity: str,
        fields: Mapping[str, JSONValue],
        *,
        record_id: str | None,
        expected_version: str | None,
        idempotency_key: str,
        sync_key: str,
    ) -> WriteResult:
        """Creates when `record_id` is None. The same `idempotency_key` must not apply twice."""
        ...

    async def delete(self, entity: str, record_id: str, *, idempotency_key: str) -> None: ...


ConnectorFactory = Callable[[ConnectorContext], Connector]
