"""Fake connector: an in-memory system with injectable faults, for tests and the chaos harness.

`FakeSystem` plays the remote service; `FakeConnector` talks to it the way a real connector talks
to an API. Systems are addressed by `config["system"]` through `SYSTEMS`, so several connectors and
worker restarts in one test process all see the same remote state.
"""

import datetime as dt
import itertools
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar

from synitree_sdk import (
    AuthError,
    Capabilities,
    ChangeQuery,
    ConflictError,
    ConnectorContext,
    EntitySchema,
    FieldSpec,
    FieldType,
    JSONValue,
    NotFoundError,
    PermanentError,
    RateLimitedError,
    Record,
    RetryableError,
    WriteResult,
)


class FaultKind(StrEnum):
    FAIL_BEFORE = "fail_before"  # nothing happens, the call errors
    FAIL_AFTER = "fail_after"  # the write is applied, then the response is lost
    RATE_LIMIT = "rate_limit"
    PERMANENT = "permanent"
    AUTH = "auth"


@dataclass(slots=True)
class Fault:
    operation: str  # "upsert", "delete", "changes", "get", or "*"
    kind: FaultKind
    times: int = 1


@dataclass(frozen=True, slots=True)
class _Stored:
    record: Record
    sync_key: str | None


class FakeSystem:
    def __init__(
        self,
        entities: tuple[str, ...] = ("item",),
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self.entities = entities
        self.now = now
        self.calls: Counter[str] = Counter()
        self._rows: dict[str, dict[str, _Stored]] = {e: {} for e in entities}
        self._applied: dict[str, WriteResult] = {}
        self._faults: list[Fault] = []
        self._ids = itertools.count(1)
        self._versions = itertools.count(1)

    def inject(self, fault: Fault) -> None:
        self._faults.append(fault)

    def records(self, entity: str) -> list[Record]:
        return sorted((s.record for s in self._rows[entity].values()), key=_order)

    def seed(self, entity: str, fields: Mapping[str, JSONValue]) -> Record:
        """A change made directly in the remote system, outside Synitree."""
        return self._write(entity, None, dict(fields), sync_key=None)

    def _fault(self, operation: str) -> FaultKind | None:
        for fault in self._faults:
            if fault.operation in (operation, "*") and fault.times > 0:
                fault.times -= 1
                return fault.kind
        return None

    def _write(
        self, entity: str, record_id: str | None, fields: dict[str, JSONValue], sync_key: str | None
    ) -> Record:
        rows = self._table(entity)
        rid = record_id or f"{next(self._ids):08d}"
        record = Record(
            id=rid, version=str(next(self._versions)), updated_at=self.now(), fields=fields
        )
        previous = rows.get(rid)
        rows[rid] = _Stored(record, sync_key if previous is None else previous.sync_key)
        return record

    def _table(self, entity: str) -> dict[str, _Stored]:
        if entity not in self._rows:
            raise PermanentError(f"unknown entity {entity!r}")
        return self._rows[entity]


SYSTEMS: dict[str, FakeSystem] = {}


class FakeConnector:
    name: ClassVar[str] = "fake"

    def __init__(self, context: ConnectorContext) -> None:
        system = context.config.get("system", "default")
        if not isinstance(system, str) or system not in SYSTEMS:
            raise PermanentError(f"no fake system named {system!r}")
        self._system = SYSTEMS[system]
        self._idempotent = context.config.get("idempotency", True) is True

    def capabilities(self) -> Capabilities:
        return Capabilities(
            entities=frozenset(self._system.entities),
            supports_idempotency_key=self._idempotent,
            max_page_size=100,
        )

    def schema(self, entity: str) -> EntitySchema:
        self._system._table(entity)
        return EntitySchema(entity, {"title": FieldSpec(FieldType.STRING)})

    async def changes(self, entity: str, query: ChangeQuery) -> list[Record]:
        self._before("changes")
        admitted = [r for r in self._system.records(entity) if query.admits(r)]
        return admitted[: query.limit]

    async def get(self, entity: str, record_id: str) -> Record | None:
        self._before("get")
        stored = self._system._table(entity).get(record_id)
        return stored.record if stored else None

    async def find_by_sync_key(self, entity: str, sync_key: str) -> Record | None:
        self._before("find_by_sync_key")
        for stored in self._system._table(entity).values():
            if stored.sync_key == sync_key:
                return stored.record
        return None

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
        kind = self._before("upsert")
        if self._idempotent and idempotency_key in self._system._applied:
            return self._system._applied[idempotency_key]
        if record_id is not None:
            current = self._system._table(entity).get(record_id)
            if current is None:
                raise NotFoundError(f"{entity} {record_id} does not exist")
            if expected_version is not None and current.record.version != expected_version:
                raise ConflictError(f"{entity} {record_id} changed")
        record = self._system._write(entity, record_id, dict(fields), sync_key)
        result = WriteResult(record.id, record.version)
        if self._idempotent:
            self._system._applied[idempotency_key] = result
        if kind is FaultKind.FAIL_AFTER:
            raise RetryableError("connection reset after the write was applied")
        return result

    async def delete(self, entity: str, record_id: str, *, idempotency_key: str) -> None:
        kind = self._before("delete")
        rows = self._system._table(entity)
        stored = rows.get(record_id)
        if stored is None:
            raise NotFoundError(f"{entity} {record_id} does not exist")
        if not stored.record.deleted:
            tombstone = replace(
                stored.record,
                deleted=True,
                version=str(next(self._system._versions)),
                updated_at=self._system.now(),
            )
            rows[record_id] = replace(stored, record=tombstone)
        if kind is FaultKind.FAIL_AFTER:
            raise RetryableError("connection reset after the delete was applied")

    def _before(self, operation: str) -> FaultKind | None:
        self._system.calls[operation] += 1
        kind = self._system._fault(operation)
        if kind is FaultKind.FAIL_BEFORE:
            raise RetryableError(f"{operation} timed out")
        if kind is FaultKind.RATE_LIMIT:
            raise RateLimitedError(f"{operation} rate limited", retry_after=1.0)
        if kind is FaultKind.PERMANENT:
            raise PermanentError(f"{operation} rejected")
        if kind is FaultKind.AUTH:
            raise AuthError("credentials rejected")
        return kind


def _order(record: Record) -> tuple[dt.datetime, str]:
    return record.updated_at, record.id
