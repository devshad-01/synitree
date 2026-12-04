"""PostgreSQL adapter for the sync-pair port."""

import datetime as dt
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from psycopg import AsyncConnection, errors
from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from synitree.controlplane.sync_pairs.domain import (
    ConflictPolicy,
    DeletePolicy,
    Side,
    State,
    SyncPair,
)
from synitree.controlplane.sync_pairs.ports import SyncPairsUnitOfWork, TenantScope
from synitree.platform.db.unit_of_work import TenantUnitOfWork
from synitree.shared.errors import ConflictError, ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.json import JSONObject
from synitree.shared.mapping import Direction
from synitree.shared.pagination import PageRequest

_COLUMNS = (
    "id, tenant_id, side_a, entity_a, side_b, entity_b, direction, mapping, conflict_policy,"
    " delete_policy, state, version, created_at, updated_at"
)


@dataclass(frozen=True, slots=True)
class _Row:
    id: uuid.UUID
    tenant_id: uuid.UUID
    side_a: uuid.UUID
    entity_a: str
    side_b: uuid.UUID
    entity_b: str
    direction: str
    mapping: JSONObject
    conflict_policy: str
    delete_policy: str
    state: str
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    def to_domain(self) -> SyncPair:
        return SyncPair(
            id=self.id,
            tenant_id=TenantId(self.tenant_id),
            side_a=Side(self.side_a, self.entity_a),
            side_b=Side(self.side_b, self.entity_b),
            direction=Direction(self.direction),
            mapping=self.mapping,
            conflict_policy=ConflictPolicy(self.conflict_policy),
            delete_policy=DeletePolicy(self.delete_policy),
            state=State(self.state),
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class PgSyncPairRepository:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def lock_tenant_and_count(self) -> int:
        await self._conn.execute("SELECT 1 FROM tenants FOR UPDATE")
        cur = await self._conn.execute("SELECT count(*) FROM sync_pairs")
        row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def existing_connections(self, ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
        cur = await self._conn.execute(
            "SELECT id FROM connections WHERE id = ANY(%s)", (list(ids),)
        )
        return {row[0] for row in await cur.fetchall()}

    async def overlaps(self, side_a: Side, side_b: Side) -> bool:
        cur = await self._conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM sync_pairs
                WHERE (side_a, entity_a, side_b, entity_b) IN ((%s, %s, %s, %s), (%s, %s, %s, %s))
            )
            """,
            (
                side_a.connection_id,
                side_a.entity,
                side_b.connection_id,
                side_b.entity,
                side_b.connection_id,
                side_b.entity,
                side_a.connection_id,
                side_a.entity,
            ),
        )
        row = await cur.fetchone()
        return bool(row and row[0])

    async def add(self, pair: SyncPair) -> None:
        p = pair
        try:
            await self._conn.execute(
                f"INSERT INTO sync_pairs ({_COLUMNS}) VALUES "  # noqa: S608
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    p.id,
                    p.tenant_id,
                    p.side_a.connection_id,
                    p.side_a.entity,
                    p.side_b.connection_id,
                    p.side_b.entity,
                    p.direction,
                    Jsonb(p.mapping),
                    p.conflict_policy,
                    p.delete_policy,
                    p.state,
                    p.version,
                    p.created_at,
                    p.updated_at,
                ),
            )
        except errors.UniqueViolation as exc:
            raise ConflictError("these two sides are already paired") from exc
        except errors.ForeignKeyViolation as exc:
            # Only reachable if a connection vanished between the existence check and the insert.
            raise ValidationFailedError("a connection in this pair does not exist") from exc

    async def get(self, pair_id: uuid.UUID) -> SyncPair | None:
        async with self._conn.cursor(row_factory=class_row(_Row)) as cur:
            await cur.execute(f"SELECT {_COLUMNS} FROM sync_pairs WHERE id = %s", (pair_id,))  # noqa: S608
            row = await cur.fetchone()
        return row.to_domain() if row else None

    async def list(self, page: PageRequest) -> list[SyncPair]:
        after = page.after
        async with self._conn.cursor(row_factory=class_row(_Row)) as cur:
            await cur.execute(
                f"""
                SELECT {_COLUMNS} FROM sync_pairs
                WHERE %(created_at)s::timestamptz IS NULL
                   OR (created_at, id) > (%(created_at)s::timestamptz, %(id)s::uuid)
                ORDER BY created_at, id
                LIMIT %(limit)s
                """,  # noqa: S608
                {
                    "created_at": after.created_at if after else None,
                    "id": after.id if after else None,
                    "limit": page.limit + 1,
                },
            )
            return [row.to_domain() for row in await cur.fetchall()]

    async def update(self, pair: SyncPair, expected_version: int) -> bool:
        p = pair
        cur = await self._conn.execute(
            """
            UPDATE sync_pairs
            SET direction = %s, mapping = %s, conflict_policy = %s, delete_policy = %s,
                state = %s, version = %s, updated_at = %s
            WHERE id = %s AND version = %s
            """,
            (
                p.direction,
                Jsonb(p.mapping),
                p.conflict_policy,
                p.delete_policy,
                p.state,
                p.version,
                p.updated_at,
                p.id,
                expected_version,
            ),
        )
        return cur.rowcount == 1

    async def delete(self, pair_id: uuid.UUID) -> bool:
        cur = await self._conn.execute("DELETE FROM sync_pairs WHERE id = %s", (pair_id,))
        return cur.rowcount == 1


@dataclass(frozen=True, slots=True)
class _Pairs:
    pairs: PgSyncPairRepository


def tenant_scope(pool: AsyncConnectionPool[AsyncConnection]) -> TenantScope:
    @asynccontextmanager
    async def scope(tenant_id: TenantId) -> AsyncIterator[SyncPairsUnitOfWork]:
        async with TenantUnitOfWork(pool, tenant_id) as uow:
            yield _Pairs(PgSyncPairRepository(uow.connection))

    return scope
