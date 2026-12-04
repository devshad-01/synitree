"""PostgreSQL adapters for the tenant ports."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg_pool import AsyncConnectionPool

from synitree.controlplane.api_keys.repository import PgApiKeyRepository
from synitree.controlplane.tenants.domain import Tenant
from synitree.controlplane.tenants.ports import TenantScope, TenantUnitOfWork
from synitree.platform.db import unit_of_work
from synitree.shared.ids import TenantId


class PgTenantRepository:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def add(self, tenant: Tenant) -> None:
        await self._conn.execute(
            "INSERT INTO tenants (id, name, created_at, updated_at) VALUES (%s, %s, %s, %s)",
            (tenant.id, tenant.name, tenant.created_at, tenant.updated_at),
        )

    async def current(self) -> Tenant | None:
        # RLS leaves exactly one visible row: the scoped tenant's own.
        async with self._conn.cursor(row_factory=class_row(Tenant)) as cur:
            await cur.execute("SELECT id, name, created_at, updated_at FROM tenants")
            return await cur.fetchone()


@dataclass(frozen=True, slots=True)
class _Tenancy:
    tenants: PgTenantRepository
    keys: PgApiKeyRepository


def tenant_scope(pool: AsyncConnectionPool[AsyncConnection]) -> TenantScope:
    @asynccontextmanager
    async def scope(tenant_id: TenantId) -> AsyncIterator[TenantUnitOfWork]:
        async with unit_of_work.TenantUnitOfWork(pool, tenant_id) as uow:
            yield _Tenancy(PgTenantRepository(uow.connection), PgApiKeyRepository(uow.connection))

    return scope
