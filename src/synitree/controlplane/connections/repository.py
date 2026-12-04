"""PostgreSQL adapter for the connection port."""

import datetime as dt
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from psycopg import AsyncConnection, errors
from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from synitree.controlplane.connections.domain import Connection
from synitree.controlplane.connections.ports import ConnectionsUnitOfWork, TenantScope
from synitree.platform.db.unit_of_work import TenantUnitOfWork
from synitree.shared.errors import ConflictError
from synitree.shared.ids import TenantId
from synitree.shared.json import JSONObject
from synitree.shared.pagination import PageRequest
from synitree.shared.sealed import Sealed

_COLUMNS = (
    "id, tenant_id, name, connector, base_url, config, credentials, credentials_key_id,"
    " version, created_at, updated_at"
)


@dataclass(frozen=True, slots=True)
class _Row:
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    connector: str
    base_url: str
    config: JSONObject
    credentials: bytes
    credentials_key_id: str
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    def to_domain(self) -> Connection:
        return Connection(
            id=self.id,
            tenant_id=TenantId(self.tenant_id),
            name=self.name,
            connector=self.connector,
            base_url=self.base_url,
            config=self.config,
            credentials=Sealed(self.credentials_key_id, self.credentials),
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class PgConnectionRepository:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def lock_tenant_and_count(self) -> int:
        await self._conn.execute("SELECT 1 FROM tenants FOR UPDATE")
        cur = await self._conn.execute("SELECT count(*) FROM connections")
        row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def add(self, connection: Connection) -> None:
        c = connection
        try:
            await self._conn.execute(
                f"INSERT INTO connections ({_COLUMNS}) VALUES "  # noqa: S608
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    c.id,
                    c.tenant_id,
                    c.name,
                    c.connector,
                    c.base_url,
                    Jsonb(c.config),
                    c.credentials.blob,
                    c.credentials.key_id,
                    c.version,
                    c.created_at,
                    c.updated_at,
                ),
            )
        except errors.UniqueViolation as exc:
            raise ConflictError(f"a connection named {c.name!r} already exists") from exc

    async def get(self, connection_id: uuid.UUID) -> Connection | None:
        async with self._conn.cursor(row_factory=class_row(_Row)) as cur:
            await cur.execute(f"SELECT {_COLUMNS} FROM connections WHERE id = %s", (connection_id,))  # noqa: S608
            row = await cur.fetchone()
        return row.to_domain() if row else None

    async def list(self, page: PageRequest) -> list[Connection]:
        after = page.after
        async with self._conn.cursor(row_factory=class_row(_Row)) as cur:
            await cur.execute(
                f"""
                SELECT {_COLUMNS} FROM connections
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

    async def update(self, connection: Connection, expected_version: int) -> bool:
        c = connection
        try:
            cur = await self._conn.execute(
                """
                UPDATE connections
                SET name = %s, base_url = %s, config = %s, credentials = %s,
                    credentials_key_id = %s, version = %s, updated_at = %s
                WHERE id = %s AND version = %s
                """,
                (
                    c.name,
                    c.base_url,
                    Jsonb(c.config),
                    c.credentials.blob,
                    c.credentials.key_id,
                    c.version,
                    c.updated_at,
                    c.id,
                    expected_version,
                ),
            )
        except errors.UniqueViolation as exc:
            raise ConflictError(f"a connection named {c.name!r} already exists") from exc
        return cur.rowcount == 1

    async def delete(self, connection_id: uuid.UUID) -> bool:
        try:
            cur = await self._conn.execute(
                "DELETE FROM connections WHERE id = %s", (connection_id,)
            )
        except errors.ForeignKeyViolation as exc:
            raise ConflictError(
                "the connection is used by a sync pair; delete the pair first"
            ) from exc
        return cur.rowcount == 1


@dataclass(frozen=True, slots=True)
class _Connections:
    connections: PgConnectionRepository


def tenant_scope(pool: AsyncConnectionPool[AsyncConnection]) -> TenantScope:
    @asynccontextmanager
    async def scope(tenant_id: TenantId) -> AsyncIterator[ConnectionsUnitOfWork]:
        async with TenantUnitOfWork(pool, tenant_id) as uow:
            yield _Connections(PgConnectionRepository(uow.connection))

    return scope
