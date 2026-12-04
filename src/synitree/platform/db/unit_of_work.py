"""Units of work: the only way services get a transaction (ADR-0008).

`TenantUnitOfWork` sets `app.tenant_id` with `set_config(..., is_local => true)`, so the
setting dies with the transaction and a pooled connection can't carry one tenant's scope
into the next.
"""

from contextlib import AsyncExitStack
from types import TracebackType
from typing import Self, override

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from synitree.shared.ids import TenantId


class UnitOfWorkError(Exception):
    pass


class _UnitOfWork:
    def __init__(self, pool: AsyncConnectionPool[AsyncConnection]) -> None:
        self._pool = pool
        self._stack: AsyncExitStack | None = None
        self._conn: AsyncConnection | None = None

    @property
    def connection(self) -> AsyncConnection:
        if self._conn is None:
            raise UnitOfWorkError("unit of work used outside its `async with` block")
        return self._conn

    async def __aenter__(self) -> Self:
        if self._stack is not None:
            raise UnitOfWorkError("a unit of work can't be entered twice")
        stack = AsyncExitStack()
        try:
            conn = await stack.enter_async_context(self._pool.connection())
            await stack.enter_async_context(conn.transaction())
            await self._begin(conn)
        except BaseException as exc:
            await stack.__aexit__(type(exc), exc, exc.__traceback__)
            raise
        self._stack, self._conn = stack, conn
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        stack, self._stack, self._conn = self._stack, None, None
        if stack is not None:
            await stack.__aexit__(exc_type, exc, tb)

    async def _begin(self, conn: AsyncConnection) -> None:
        pass


class TenantUnitOfWork(_UnitOfWork):
    """A transaction as `synitree_app`, scoped to one tenant by row-level security."""

    def __init__(self, pool: AsyncConnectionPool[AsyncConnection], tenant_id: TenantId) -> None:
        if tenant_id.int == 0:
            raise UnitOfWorkError("a tenant unit of work needs a real tenant id, not the nil UUID")
        super().__init__(pool)
        self.tenant_id = tenant_id

    @override
    async def _begin(self, conn: AsyncConnection) -> None:
        await conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(self.tenant_id),))


class SystemUnitOfWork(_UnitOfWork):
    """A transaction as `synitree_system`, for the narrow cross-tenant operations granted to it."""
