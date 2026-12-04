"""The isolation guarantee M0 exists to prove: RLS fails closed, and scope never leaks."""

import uuid

import psycopg
import pytest

from synitree.platform.db.pools import Database
from synitree.platform.db.unit_of_work import SystemUnitOfWork, TenantUnitOfWork
from synitree.shared.ids import TenantId


async def _create_tenant(db: Database, name: str) -> TenantId:
    assert db.system is not None
    async with SystemUnitOfWork(db.system) as uow:
        cur = await uow.connection.execute(
            "INSERT INTO tenants (name) VALUES (%s) RETURNING id", (name,)
        )
        row = await cur.fetchone()
    assert row is not None
    return TenantId(row[0])


async def _visible_ids(db: Database, tenant: TenantId) -> set[uuid.UUID]:
    async with TenantUnitOfWork(db.app, tenant) as uow:
        cur = await uow.connection.execute("SELECT id FROM tenants")
        return {row[0] for row in await cur.fetchall()}


async def test_unscoped_app_connection_sees_nothing(database: Database) -> None:
    await _create_tenant(database, "unscoped-check")
    async with database.app.connection() as conn:
        cur = await conn.execute("SELECT count(*) FROM tenants")
        row = await cur.fetchone()
    assert row == (0,)


async def test_tenant_sees_only_itself(database: Database) -> None:
    acme = await _create_tenant(database, "acme")
    globex = await _create_tenant(database, "globex")
    assert await _visible_ids(database, acme) == {acme}
    assert await _visible_ids(database, globex) == {globex}


async def test_tenant_cannot_write_another_tenants_row(database: Database) -> None:
    acme = await _create_tenant(database, "acme-writer")
    globex = await _create_tenant(database, "globex-target")

    async with TenantUnitOfWork(database.app, acme) as uow:
        cur = await uow.connection.execute(
            "UPDATE tenants SET name = 'hijacked' WHERE id = %s", (globex,)
        )
        assert cur.rowcount == 0

    async def forge() -> None:
        async with TenantUnitOfWork(database.app, acme) as uow:
            await uow.connection.execute(
                "INSERT INTO tenants (id, name) VALUES (%s, 'forged')", (uuid.uuid4(),)
            )

    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        await forge()


async def test_scope_does_not_outlive_the_transaction(database: Database) -> None:
    acme = await _create_tenant(database, "acme-scoped")
    assert await _visible_ids(database, acme) == {acme}

    async with database.app.connection() as conn:
        cur = await conn.execute("SELECT current_setting('app.tenant_id', true)")
        row = await cur.fetchone()
    assert row in {(None,), ("",)}


async def test_failed_unit_of_work_rolls_back(database: Database) -> None:
    acme = await _create_tenant(database, "acme-rollback")

    async def rename_then_fail() -> None:
        async with TenantUnitOfWork(database.app, acme) as uow:
            await uow.connection.execute(
                "UPDATE tenants SET name = 'changed' WHERE id = %s", (acme,)
            )
            raise RuntimeError

    with pytest.raises(RuntimeError):
        await rename_then_fail()

    async with TenantUnitOfWork(database.app, acme) as uow:
        cur = await uow.connection.execute("SELECT name FROM tenants")
        assert await cur.fetchone() == ("acme-rollback",)


async def test_ping_reports_database_health(database: Database) -> None:
    assert await database.ping()
    unreachable = Database("postgresql://nobody@127.0.0.1:1/none", None, max_size=1)
    assert not await unreachable.ping()
