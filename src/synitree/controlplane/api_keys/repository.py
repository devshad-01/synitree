"""PostgreSQL adapters for the API-key ports."""

import datetime as dt
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg_pool import AsyncConnectionPool

from synitree.controlplane.api_keys.domain import ApiKey
from synitree.controlplane.api_keys.ports import (
    ApiKeysUnitOfWork,
    LookupUnitOfWork,
    SystemScope,
    TenantScope,
)
from synitree.platform.db.unit_of_work import SystemUnitOfWork, TenantUnitOfWork
from synitree.shared.ids import TenantId
from synitree.shared.pagination import PageRequest

_COLUMNS = "id, tenant_id, name, prefix, secret_hash, created_at, last_used_at, revoked_at"


class PgApiKeyRepository:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def add(self, key: ApiKey) -> None:
        await self._conn.execute(
            f"INSERT INTO api_keys ({_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",  # noqa: S608
            (
                key.id,
                key.tenant_id,
                key.name,
                key.prefix,
                key.secret_hash,
                key.created_at,
                key.last_used_at,
                key.revoked_at,
            ),
        )

    async def get(self, key_id: uuid.UUID) -> ApiKey | None:
        async with self._conn.cursor(row_factory=class_row(ApiKey)) as cur:
            await cur.execute(f"SELECT {_COLUMNS} FROM api_keys WHERE id = %s", (key_id,))  # noqa: S608
            return await cur.fetchone()

    async def list(self, page: PageRequest) -> list[ApiKey]:
        after = page.after
        async with self._conn.cursor(row_factory=class_row(ApiKey)) as cur:
            await cur.execute(
                f"""
                SELECT {_COLUMNS} FROM api_keys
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
            return await cur.fetchall()

    async def revoke(self, key_id: uuid.UUID, at: dt.datetime) -> bool:
        cur = await self._conn.execute(
            "UPDATE api_keys SET revoked_at = %s WHERE id = %s AND revoked_at IS NULL",
            (at, key_id),
        )
        return cur.rowcount == 1


class PgKeyLookup:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def by_prefix(self, prefix: str) -> ApiKey | None:
        async with self._conn.cursor(row_factory=class_row(ApiKey)) as cur:
            await cur.execute(f"SELECT {_COLUMNS} FROM api_keys WHERE prefix = %s", (prefix,))  # noqa: S608
            return await cur.fetchone()

    async def touch(self, key_id: uuid.UUID, at: dt.datetime) -> None:
        await self._conn.execute(
            "UPDATE api_keys SET last_used_at = %s WHERE id = %s", (at, key_id)
        )


@dataclass(frozen=True, slots=True)
class _Keys:
    keys: PgApiKeyRepository


@dataclass(frozen=True, slots=True)
class _Lookup:
    lookup: PgKeyLookup


def tenant_scope(pool: AsyncConnectionPool[AsyncConnection]) -> TenantScope:
    @asynccontextmanager
    async def scope(tenant_id: TenantId) -> AsyncIterator[ApiKeysUnitOfWork]:
        async with TenantUnitOfWork(pool, tenant_id) as uow:
            yield _Keys(PgApiKeyRepository(uow.connection))

    return scope


def system_scope(pool: AsyncConnectionPool[AsyncConnection]) -> SystemScope:
    @asynccontextmanager
    async def scope() -> AsyncIterator[LookupUnitOfWork]:
        async with SystemUnitOfWork(pool) as uow:
            yield _Lookup(PgKeyLookup(uow.connection))

    return scope
