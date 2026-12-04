import uuid

import pytest
from psycopg_pool import AsyncConnectionPool

from synitree.platform.db.unit_of_work import TenantUnitOfWork, UnitOfWorkError
from synitree.shared.ids import TenantId


@pytest.fixture
def pool() -> AsyncConnectionPool:
    return AsyncConnectionPool("postgresql://unused@localhost/x", open=False)


def test_nil_tenant_is_rejected(pool: AsyncConnectionPool) -> None:
    with pytest.raises(UnitOfWorkError, match="nil UUID"):
        TenantUnitOfWork(pool, TenantId(uuid.UUID(int=0)))


def test_connection_unavailable_outside_block(pool: AsyncConnectionPool) -> None:
    uow = TenantUnitOfWork(pool, TenantId(uuid.uuid4()))
    with pytest.raises(UnitOfWorkError, match="outside"):
        _ = uow.connection
